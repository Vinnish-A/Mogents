// 当场辨认关窗私聊。每个会话只留最近四轮意图，不保留原话，不向剧情服务提交。
(function (WW) {
  function intent(s) {
    if (/为什么不让|不让(?:我)?(?:走|关|退)|不能(?:走|关|退)|关不掉|退不出|走不了/.test(s)) return 'exit';
    if (/别再?吓|吓死|吓人|好吓|吓到|被吓|恐怖|可怕|害怕|我怕|好怕|有点怕|怕你|别过来|离我远|别靠近|救命|瘆人|发毛|发抖/.test(s)
        && !/不(?:再|怎么|太)?(?:害)?怕|没(?:有)?(?:被)?吓/.test(s)) return 'fear';
    if (/不(?:想|会|打算|要|准备|用|敢)?(?:再|真)?(?:走|离开|关|退|下线|跑)|不去了|留下|陪(?:着)?你|再(?:待|呆|坐|看|留|等|陪|聊)|先不走|不点了|点错|误触|手滑|取消/.test(s)
        || /^(好[的呀吧啊]?|行吧|嗯好|听你的|算了|那好吧|不[啊啦]?)$/.test(s)) return 'stay';
    if (/退出|关掉|关了|关闭|关机|关窗|关电脑|右上角|关直播|下线|最小化|任务栏|点叉|点这个|alt\+?f4|强退|卸载|拦得住|能走|可以走|让我走|走了会|走会|走吗|走了呢|离开会|跑得掉|放我走|会死吗/.test(s)) return 'exit';
    if (/盯|看着我|看我|看得到我|看到我|看得见我|眼睛|偷窥|监视|跟着我|跟踪|别看|每个直播间|到处都是你|好多个你/.test(s)) return 'eyes';
    if (/你(?:到底|究竟)?是(?:谁|誰|人|鬼|什么)|你叫什么/.test(s)) return 'who';
    if (/你(?:到底|现在)?在哪|你去哪|在哪儿|在不在|你在吗|人呢|去哪了|怎么不见|找不到你|空椅|椅子/.test(s)) return 'where';
    if (/你(?:怎么|还)?(?:不)?(?:困|睡)/.test(s)) return 'wake';
    if (/困|休息|睡|晚安|熬夜|躺|明早|早起/.test(s) && !/不困|不睡|睡不着|睡不下|不想睡/.test(s)) return 'sleep';
    if (/有(?:点|些|急|个|别的)?事|忙|上班|开会|上课|早八|作业|考试|出门|去吃|吃饭|外卖|接电话|电话来了|没空|没时间|来不及|洗澡|厕所|家里|赶车|没电/.test(s)) return 'busy';
    if (/再见|回见|拜拜|拜了|明天见|走了|要走|想走|得走|该走|我走|告辞|离开|溜了|先下|下了|886|bye|再也不来|不来了|告别/.test(s)) return 'bye';
    if (/为什么|怎么|怎样|干嘛|干什么|为啥|说什么|凭什么|到底|意思|问题|什么|吗$|呢$|谁|\?/.test(s)) return 'ask';
    return 'other';
  }

  WW.closeChat = function (act, initial = {}) {
    if (act !== 'III' && act !== 'IV') throw new RangeError('关窗私聊只在第三、四幕开放');
    const bank = WW.closeLines[act];
    const recent = [];
    const counts = new Map();
    let opens = 0, current = initial, last = '';
    function line(key) {
      const choices = (act === 'IV' && current.empty && WW.closeLines.empty[key]) || bank[key];
      const index = counts.get(key) || 0;
      counts.set(key, index + 1);
      last = key;
      const name = current.name?.trim();
      return choices[index % choices.length].replace('{name}', () => name ? name + '，' : '');
    }

    function open(options = initial) {
      current = options;
      if (opens++ === 0) return line(current.away ? 'away' : 'opening');
      return line(recent.at(-1) === 'stay' ? 'recall' : 'reopen');
    }

    function reply(text) {
      if (!text.trim()) return '';
      const s = text.normalize('NFKC').toLowerCase().replace(/[\s。.!！、，,~～…]+/gu, '');
      const previous = recent.at(-1);
      let kind = intent(s), key = kind;
      if (/^(那)?你呢\?*$/.test(s) && recent.includes('sleep')) {
        key = kind = 'wake';
      } else if (/^(嗯+|对[啊呀的]?|是[啊呀的]?|要|没错|y(es)?)$/.test(s) && /^(opening|away)$/.test(last)) {
        key = kind = 'bye';
      } else if (kind === 'ask' && /^(那|所以|到底)?(为什么[呀啊呢]?|为啥|怎么了|怎么说|干嘛|然后呢|什么意思|凭什么|\?+)\?*$/.test(s)) {
        const cause = recent.findLast(tag => bank['why_' + tag]);
        if (cause && last !== 'reopen' && last !== 'recall') key = 'why_' + cause;
      } else if (kind === 'stay') {
        if (previous === 'fear') key = 'worried';
        else if (previous === 'bye' || previous === 'exit') key = 'relieved';
      } else if (kind === 'bye' && previous === 'stay') {
        key = 'stayed';
      }
      recent.push(kind);
      if (recent.length > 4) recent.shift();
      return line(key);
    }
    return {open, reply};
  };
})(window.WW);
