import { useEffect, useMemo, useRef, useState } from 'react';
import { createRoot } from 'react-dom/client';
import { createClient, offline, swagger } from './api';
import { Alerts, Badge, Card, Events, Incidents, Nodes } from './views';
import { date, labels } from './format';
import './style.css';

const pages = { home:'Сводка', nodes:'Серверы', incidents:'Инциденты', alerts:'Telegram', events:'Журнал событий', subscriptions:'Подписки и оплаты', rules:'Правила', settings:'Интеграции' };
const initialRule = {name:'',kind:'',count:1,seconds:60,level:'info',chat:'demo',topic:'',enabled:true};
const periods = {1:'1 ч',24:'24 ч',168:'7 дней',0:'Всё время'};

function Modal({ title, children, close }) {
  const ref = useRef();
  useEffect(() => { ref.current.showModal(); }, []);
  return <dialog ref={ref} onCancel={close}>
    <div className="row"><h2>{title}</h2><button className="link push" aria-label="Закрыть" onClick={close}>✕</button></div>
    {children}
  </dialog>;
}
function Field({ name, label, value, type = 'text', required = true, ...props }) {
  return <label>{label}<input name={name} defaultValue={value ?? ''} type={type} required={required} {...props} /></label>;
}
function Destination({ value }) {
  return <><Field name="chat" label="ID чата или demo" value={value.chat} />
    <Field name="topic" label="ID темы" value={value.topic} type="number" min="1" required={false} /></>;
}
function App() {
  const [token, setToken] = useState(() => offline ? '' : sessionStorage.getItem('pulse') || '');
  const [mode, setMode] = useState(() => offline ? 'demo' : localStorage.getItem('pulse-mode') || 'demo');
  const [hours, setHours] = useState('24');
  const [page, setPage] = useState('home');
  const [data, setData] = useState(null);
  const [notice, setNotice] = useState('');
  const [modal, setModal] = useState(null);
  const [busy, setBusy] = useState(false);
  const [query, setQuery] = useState('');
  const [filter, setFilter] = useState('');
  const [menu, setMenu] = useState(false);
  const [theme, setTheme] = useState(() => localStorage.getItem('pulse-theme') || 'auto');
  const client = useMemo(() => createClient(token, mode), [token, mode]);
  const version = useRef(0);

  function logout() {
    version.current++;
    sessionStorage.removeItem('pulse');
    setToken(''); setData(null);
  }
  async function load() {
    if (!token && !offline) return;
    const generation = ++version.current;
    try {
      const result = await client('/dashboard?hours=' + hours);
      if (generation === version.current) setData(result);
    } catch (error) {
      if (generation !== version.current) return;
      if (error.message === 'Проверьте ключ доступа') logout();
      setNotice(error.message);
    }
  }
  useEffect(() => {
    load();
    const interval = setInterval(() => { if (!document.hidden) load(); }, 10000);
    return () => { version.current++; clearInterval(interval); };
  }, [client, hours]);
  useEffect(() => {
    const media = matchMedia('(prefers-color-scheme: dark)');
    const update = () => document.body.classList.toggle('dark', theme === 'dark' || theme === 'auto' && media.matches);
    localStorage.setItem('pulse-theme', theme);
    update();
    media.addEventListener('change', update);
    return () => media.removeEventListener('change', update);
  }, [theme]);
  function go(next) {
    setPage(next); setQuery(''); setFilter(''); setMenu(false);
    window.scrollTo(0, 0);
  }
  async function action(path, method = 'POST', body) {
    if (busy) return;
    setBusy(true); setNotice('');
    try {
      await client(path, method, body);
      await load();
      setModal(null);
      setNotice('Готово');
    } catch (error) { setNotice(error.message); }
    finally { setBusy(false); }
  }
  function submit(event, path, method, transform = x => x) {
    event.preventDefault();
    action(path, method, transform(Object.fromEntries(new FormData(event.currentTarget))));
  }
  if (!token && !offline) return <form className="card login" onSubmit={event => {
    event.preventDefault();
    const key = new FormData(event.currentTarget).get('key').trim();
    sessionStorage.setItem('pulse', key); setNotice(''); setToken(key);
  }}>
    <b>Pulse</b><h1>Вход в панель</h1><Field label="Ключ доступа" name="key" type="password" />
    <button className="primary">Войти</button>{notice && <p role="alert">{notice}</p>}
  </form>;
  if (!data) return <section className="card login"><h2>Pulse</h2><p>{notice || 'Загрузка данных…'}</p>{notice && <button onClick={load}>Повторить</button>}</section>;

  const nodeModal = node => setModal({ type:'node', value:node });
  const ackModal = incident => setModal({ type:'ack', value:incident });
  const link = (to, label = 'Все →') => <button className="link" onClick={() => go(to)}>{label}</button>;
  const active = data.incidents.filter(i => !i.end);
  const metric = (label, value, hint) => <div className="card metric"><small>{label}</small><div className="num">{value}</div><small>{hint}</small></div>;
  const subscriptions = data.events.filter(e => /^(subscription|payment)\./.test(e.kind));
  const records = { nodes:data.nodes, incidents:data.incidents, alerts:data.alerts, events:data.events, subscriptions }[page];
  const classify = row => page === 'incidents' ? row.end ? 'Закрыт' : row.ack ? 'В работе' : 'Открыт' : row.state || row.kind;
  const filtered = records?.filter(row => (!filter || filter === classify(row)) && JSON.stringify(row).toLowerCase().includes(query.toLowerCase()));
  function exportRows() {
    const url = URL.createObjectURL(new Blob([JSON.stringify(filtered, null, 2)], {type:'application/json'}));
    const a = document.createElement('a'); a.href = url; a.download = 'pulse-' + page + '.json'; a.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }
  const routeButton = <button onClick={() => setModal({type:'route', value:data.route})}>Настроить</button>;
  const performScenario = (step, node) => action('/scenario/' + step + '?node=' + encodeURIComponent(node || ''));
  const close = () => { setModal(null); setNotice(''); };
  const entry = modal?.value;

  return <>
    <aside className={menu ? 'open' : ''}>
      <div className="brand"><div className="mark">P</div><div><b>Pulse</b><small>Центр мониторинга</small></div></div>
      <nav>{Object.entries(pages).map(([id, name]) => <button key={id} className={'nav ' + (page === id ? 'active' : '')} onClick={() => go(id)}>{name}{id === 'incidents' && active.length > 0 && <span className="push badge down">{active.length}</span>}</button>)}
        {!offline && <a className="nav" href={swagger} target="_blank" rel="noreferrer">Swagger API ↗</a>}
      </nav><footer><div className="tabs">{[['light','Свет'],['dark','Тьма'],['auto','Авто']].map(([id,label]) => <button key={id} className={id === theme ? 'active' : ''} onClick={() => setTheme(id)}>{label}</button>)}</div>
        <button className="nav" onClick={offline ? () => location.reload() : logout}>{offline ? 'Начать заново' : 'Выйти'}</button>
      </footer>
    </aside>
    <main>
      <header><button id="menu" onClick={() => setMenu(!menu)} aria-label="Меню">☰</button><b>{pages[page]}</b>
        <div className="push" />{offline ? <small>Интерактивное демо</small> : <select value={mode} aria-label="Режим" onChange={event => {
          localStorage.setItem('pulse-mode', event.target.value);
          setMode(event.target.value); setData(null);
        }}><option value="demo">Демо</option><option value="live">Рабочий режим</option></select>}
        <button className="icon" aria-label="Обновить" onClick={load}>↻</button>
      </header>
      <div className="content">
        <div className="head"><div><h1>{page === 'home' ? 'Обзор системы' : pages[page]}</h1><p>{mode === 'demo' ? 'Тестовые данные · Без отправки в Telegram' : 'Рабочие данные'}</p></div>
          {['home','alerts','events','subscriptions'].includes(page) && <div className="tabs push">{['1','24','168','0'].map(id => <button key={id} className={id === hours ? 'active' : ''} onClick={() => setHours(id)}>{periods[id]}</button>)}</div>}
          {mode === 'demo' && ['home','nodes'].includes(page) && <button className="primary" onClick={() => setModal({type:'scenario'})}>Сценарий</button>}
          {page === 'nodes' && routeButton}
          {page === 'alerts' && <button className="primary" onClick={() => setModal({type:'summary'})}>Сводка серверов</button>}
          {page === 'rules' && <button className="primary push" onClick={() => setModal({type:'rule', value:initialRule})}>Добавить правило</button>}
        </div>

        {page === 'home' && <>
          <div className="metrics">
            {metric('В норме сейчас', data.nodes.filter(n => n.state === 'up').length + ' / ' + data.nodes.length, 'Предупреждений · ' + data.nodes.filter(n => n.state === 'warn').length)}
            {metric('Успешные проверки', data.stats.n ? (100 * data.stats.good / data.stats.n).toFixed(1) + ' %' : '—', data.stats.n + ' проверок')}
            {metric('Уведомления', data.states.reduce((total,x) => total + x.n,0), 'В очереди · ' + data.pending)}
            {metric('Новые подписки', data.kinds.find(x => x.kind === 'subscription.created')?.n || 0, 'Отказов оплаты · ' + (data.kinds.find(x => x.kind === 'payment.failed')?.n || 0))}
          </div>
          {active.length > 0 && <div className="notice row"><b>Открытых инцидентов · {active.length}</b><span className="push">{link('incidents','Подробнее →')}</span></div>}
          <div className="columns"><Card title="Состояние серверов" action={link('nodes')}><Nodes items={data.nodes.slice(0,8)} open={nodeModal} /></Card>
            <div className="stack"><Card title="Лента Telegram" action={link('alerts')}><Alerts items={data.alerts.slice(0,4)} /></Card>
              <Card title="Инциденты" action={link('incidents')}><Incidents items={data.incidents.slice(0,2)} acknowledge={ackModal} /></Card></div>
          </div>
        </>}
        {records && <>
          <div className="row actions"><input aria-label="Поиск" placeholder="Поиск по записям" value={query} onChange={e => setQuery(e.target.value)} />
            <select aria-label="Фильтр" value={filter} onChange={e => setFilter(e.target.value)}><option value="">Все записи</option>{[...new Set(records.map(classify))].map(id => <option value={id} key={id}>{labels[id] || id}</option>)}</select>
            <button onClick={exportRows}>Экспорт JSON</button>
          </div>
          <Card title={pages[page] + ' · ' + filtered.length}>
            {page === 'nodes' ? <Nodes items={filtered} open={nodeModal} /> :
              page === 'incidents' ? <Incidents items={filtered} acknowledge={ackModal} /> :
              page === 'alerts' ? <Alerts items={filtered} preview={a => setModal({type:'preview',value:a})} retry={a => setModal({type:'retry',value:a})} /> :
              <Events items={filtered} />}
          </Card>
        </>}
        {page === 'rules' && <Card title="Правила событий" action={routeButton}>{data.rules.map(rule => <article key={rule.id} className="entry">
          <div className="row"><Badge type={rule.enabled ? 'up' : 'stale'}>{rule.enabled ? 'Активно' : 'Выключено'}</Badge><b>{rule.name}</b>
            <div className="push"><button className="link" onClick={() => setModal({type:'rule',value:rule})}>Изменить</button><button className="link" onClick={() => setModal({type:'delete',value:rule})}>Удалить</button></div>
          </div><p>{rule.kind} · {rule.count} за {rule.seconds} с · Чат {rule.chat}{rule.topic ? ' / ' + rule.topic : ''}</p>
        </article>)}</Card>}
        {page === 'settings' && <div className="stack">
          <Card title="Источник проверок"><div className="body"><p>{data.source.state}{data.source.last && ' · ' + date(data.source.last)}</p>
            {mode === 'live' && <button onClick={() => action('/poll')}>Запросить логи</button>}</div></Card>
          <Card title="Telegram и мониторинг" action={routeButton}><div className="body"><p>Получатель · {data.route.chat}</p><p>Порог аварии · {data.route.threshold} подряд</p><p>Срок актуальности · {data.route.stale_minutes} мин</p></div></Card>
          {!offline && <Card title="Доступ к API"><div className="body"><p>ADMIN_KEY управляет сервисом. INGEST_KEY принимает события и проверки.</p><a href={swagger} target="_blank" rel="noreferrer">Открыть Swagger ↗</a></div></Card>}
        </div>}
      </div>
    </main>
    {modal && <Modal title={modal.type === 'node' ? entry.country + ' · ' + entry.node : ({scenario:'Тестовый сценарий',ack:'Взять инцидент в работу',route:'Мониторинг серверов',rule:'Правило событий',delete:'Удалить правило?',summary:'Сводка серверов',preview:'Сообщение',retry:'Повторить отправку?'})[modal.type]} close={close}>
      {modal.type === 'node' && <><p>{entry.service} · {date(entry.last)} МСК</p><Badge type={entry.state} /><p>{entry.error}</p>
        {mode === 'demo' && <div className="row"><button disabled={busy} onClick={() => performScenario('fail',entry.node)}>Имитировать сбой</button>
          {!!entry.failures && <button disabled={busy} onClick={() => performScenario('recover',entry.node)}>Восстановить</button>}</div>}
        <div className="scroll">{entry.history.slice().reverse().map((h,i) => <div key={i} className="entry"><small>{date(h.ts)}</small>{h.ok ? 'Успешно · ' + h.ms + ' мс' : h.error}</div>)}</div></>}
      {modal.type === 'scenario' && <div className="stack"><p>Изменения отображаются только в режиме демо. Выберите сервер для сбоя или восстановления в разделе «Серверы».</p>
        <button onClick={() => {close(); go('nodes');}}>Выбрать сервер</button><button disabled={busy} onClick={() => performScenario('refresh')}>Повторить последний прогон</button>
        <button disabled={busy} onClick={() => action('/demo')}>Создать тестовые события</button>
        <button disabled={busy} onClick={() => { if (confirm('Заменить тестовую историю исходными данными?')) performScenario('reset'); }}>Восстановить демоданные</button></div>}
      {modal.type === 'ack' && <form onSubmit={e => submit(e,'/incidents/' + entry.id + '/ack','POST')}><Field name="note" label="Комментарий" required={false} maxLength="250" /><button className="primary" disabled={busy}>Подтвердить</button></form>}
      {modal.type === 'route' && <form onSubmit={e => submit(e,'/monitor','PUT',v => ({...v,topic:v.topic || null}))}>
        <Field name="threshold" label="Сбоев подряд до аварии" value={entry.threshold} type="number" min="1" max="10" />
        <Field name="stale_minutes" label="Срок актуальности в минутах" value={entry.stale_minutes} type="number" min="1" max="1440" />
        <Destination value={entry} /><button className="primary" disabled={busy}>Сохранить</button></form>}
      {modal.type === 'rule' && <form onSubmit={e => submit(e,entry.id ? '/rules/' + entry.id : '/rules',entry.id ? 'PUT' : 'POST',v => ({...v,topic:v.topic || null,enabled:!!v.enabled}))}>
        <Field name="name" label="Название" value={entry.name} maxLength="70" /><Field name="kind" label="Тип события" value={entry.kind} maxLength="64" />
        <label>Важность<select name="level" defaultValue={entry.level}><option value="info">Информация</option><option value="warning">Предупреждение</option><option value="critical">Критично</option></select></label>
        <div className="row"><Field name="count" label="Событий" value={entry.count} type="number" min="1" max="10000" /><Field name="seconds" label="За сколько секунд" value={entry.seconds} type="number" min="1" max="86400" /></div>
        <Destination value={entry} /><label><input name="enabled" type="checkbox" defaultChecked={entry.enabled} /> Активно</label><button className="primary" disabled={busy}>Сохранить</button></form>}
      {modal.type === 'delete' && <><p>{entry.name}</p><button disabled={busy} onClick={() => action('/rules/' + entry.id,'DELETE')}>Удалить</button></>}
      {['preview','summary','retry'].includes(modal.type) && <><p className="tg">{modal.type === 'summary' ? data.summary : entry.body}</p>
        {modal.type === 'summary' && <button disabled={busy} onClick={() => action('/summary')}>{data.route.chat === 'demo' ? 'Добавить в ленту' : 'Отправить в Telegram'}</button>}
        {modal.type === 'retry' && <button disabled={busy} onClick={() => action('/alerts/' + entry.id + '/retry')}>Повторить</button>}</>}
      {notice && <p role="status">{notice}</p>}
    </Modal>}
    {!modal && notice && <button id="toast" onClick={() => setNotice('')} role="status">{notice} ×</button>}
  </>;
}

createRoot(document.getElementById('root')).render(<App />);
