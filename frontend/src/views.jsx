import { date, duration, labels } from './format';

export function Card({ title, children, action }) {
  return <section className="card"><div className="cap row"><h2>{title}</h2><div className="push">{action}</div></div>{children}</section>;
}
export function Badge({ type, children }) {
  return <span className={'badge ' + type}>{children ?? labels[type]}</span>;
}
export function Nodes({ items, open }) {
  if (!items.length) return <p className="empty">Нет проверок</p>;
  return <><div className="node hdr"><span>Узел</span><span>Последние прогоны</span><span>Отклик</span><span>Статус</span></div>
    {items.map(n => <button className="node node-button" key={n.node + n.service} onClick={() => open(n)}>
      <span className="region"><span className="flag">{n.code}</span><span>{n.country}<small>{n.node} · {n.service}</small></span></span>
      <span className="history" aria-label="История проверок">{n.history.map((h, i) => <i key={i} className={h.ok ? '' : 'bad'} title={date(h.ts) + ' · ' + (h.ok ? h.ms + ' мс' : h.error)} />)}</span>
      <span className="latency">{n.ms == null ? '—' : n.ms + ' мс'}</span><Badge type={n.state} />
    </button>)}</>;
}
export function Incidents({ items, acknowledge }) {
  return items.length ? items.map(i => <article className="entry" key={i.id}>
    <div className="row"><b>{i.country} · {i.node}</b><span className="push"><Badge type={i.end ? 'up' : i.ack ? 'warn' : 'down'}>{i.end ? 'Закрыт' : i.ack ? 'В работе' : 'Открыт'}</Badge></span></div>
    <p>{i.service} · {i.error}</p><small>{date(i.start)} → {i.end ? date(i.end) : 'сейчас'} · {duration(i)}</small>
    {i.ack && <p>Принят {date(i.ack)} · {i.note}</p>}
    {!i.end && !i.ack && <button className="link" onClick={() => acknowledge(i)}>Взять в работу</button>}
  </article>) : <p className="empty">Нет инцидентов</p>;
}
export function Alerts({ items, preview, retry }) {
  return items.length ? items.map(a => <article className="entry" key={a.id}>
    <div className="row"><small>{date(a.ts)} МСК</small><span className="push"><Badge type={a.state} /></span></div>
    <p>{a.body}</p>
    {preview && <><small>Чат {a.chat}{a.topic ? ' / ' + a.topic : ''} · Попыток {a.tries} · {a.error}</small>
      <button className="link" onClick={() => preview(a)}>Просмотр</button>{a.state === 'failed' && <button className="link" onClick={() => retry(a)}>Повторить</button>}</>}
  </article>) : <p className="empty">Нет уведомлений</p>;
}
export function Events({ items }) {
  return items.length ? items.map(event => <article className="entry" key={event.id}>
    <div className="row"><b>{event.kind}</b><small className="push">{date(event.ts)} МСК</small></div>
    <p>{event.message}</p><small>ID · {event.id}</small>
  </article>) : <p className="empty">Нет событий</p>;
}
