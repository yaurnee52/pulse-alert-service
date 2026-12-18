export const date = seconds => new Date(seconds * 1000).toLocaleString('ru-RU', {
  day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit', timeZone: 'Europe/Moscow',
});
export const duration = item => Math.max(0, Math.floor(((item.end || Date.now() / 1000) - item.start) / 60)) + ' мин';
export const labels = {up:'Работает',down:'Авария',warn:'Проверить',stale:'Нет данных',sent:'Отправлено',failed:'Ошибка',pending:'В очереди',demo:'Демо'};
