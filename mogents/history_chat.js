// 空椅时这间房里只有玩家和一个观众。按这次发言选一句，不读主线聊天或私信。
window.WW.historyIntent = function (text) {
  const s=text.normalize('NFKC').toLowerCase().replace(/[\s，。！？.,!?~～…]+/gu,'');
  if(/谁在播|谁的直播间|我.{0,4}(?:开播|直播|主播)|怎么.{0,5}我的|没开播|没开直播/.test(s))return 'host';
  if(/是谁|你谁|你叫|是寞寞|^(寞寞|momo)$/.test(s))return 'who';
  if(/你在哪|你人呢|去哪|回来|座位|椅子|回去/.test(s))return 'chair';
  if(/摄像头|看见我|看到我|看得见我|盯着|眼睛|别看/.test(s))return 'eyes';
  if(/天气|下雨|雨声/.test(s))return 'rain';
  if(/开麦|说句话|听得见|听到|声音/.test(s))return 'mic';
  if(/关掉|下播|我走|走了|拜拜|再见/.test(s))return 'bye';
  if(/^(我|嗯)?在(吗|啊|的|呢|呀|这里|这儿)?$|^(嗯+|1|有事吗|怎么了)$/.test(s))return 'here';
  return 'other';
};
