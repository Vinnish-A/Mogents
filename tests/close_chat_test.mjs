import {readFileSync} from 'node:fs';
import {runInNewContext} from 'node:vm';
import {test} from 'node:test';
import assert from 'node:assert/strict';

// 同打包顺序执行两个普通脚本，只提供 WW，测试中没有网络、会话、时钟或存档。
const WW={};
for(const file of ['../../Monet/scripts/momo/close_chat.js', '../mogents/close_chat.js']){
  runInNewContext(readFileSync(new URL(file,import.meta.url),'utf8'),{window:{WW}});
}

test('托盘叫名与咒骂从第二幕起逐幕取句',()=>{
  assert.equal(WW.closeLines.I,undefined);
  assert.throws(()=>WW.closeChat('II'));
  for(const act of ['II','III','IV']){
    for(const key of ['notify','curse']){
      const lines=WW.closeLines[act][key];
      assert.equal(new Set(lines).size,4);
      assert.ok(lines.every(v=>v.startsWith('{name}') && v.length<=60));
    }
  }
});
for (const act of ['III','IV']) {
  const bank=WW.closeLines[act];
  test(act+' 关窗私聊单独识别，私聊之间不串话',()=>{
    const chat=WW.closeChat(act,{name:'阿年'});
    assert.match(chat.open(),/^阿年，/);
    assert.equal(chat.reply('  '),'');
    for(const [key,msg] of Object.entries({
      sleep:'我去睡觉啦',busy:'我有点事要忙',stay:'手滑了，我不走了',
      ask:'为什么呀？',fear:'好吓人啊',bye:'明天见',exit:'为什么不能走？',
      where:'你去哪了？',eyes:'你怎么一直看着我',who:'你是谁',other:'窗外有雨'
    })){
      const dm=WW.closeChat(act);
      dm.open();
      const first=dm.reply(msg),second=dm.reply(msg);
      assert.ok(bank[key].includes(first) && bank[key].includes(second),key);
      assert.notEqual(first,second);
    }
    assert.equal(chat.reply('我好困'),bank.sleep[0]);
    assert.equal(chat.reply('那你呢'),bank.wake[0]);
    assert.equal(chat.reply('为什么？'),bank.why_sleep[0]);
    assert.equal(chat.reply('我先不关了'),bank.stay[0]);
    assert.equal(chat.open(),bank.recall[0]);
    assert.equal(chat.reply('再见'),bank.stayed[0]);
    assert.equal(WW.closeChat(act).reply('为什么？'),bank.ask[0]);
    assert.equal(WW.closeChat(act,{away:true}).open(),bank.away[0].replace('{name}',''));
  });
}

test('空椅与回座用不同句子，认得上次的意思但不保留玩家原话',()=>{
  const dm=WW.closeChat('IV',{empty:true,away:true,name:'$&'});
  assert.ok(dm.open().startsWith('$&，'));
  assert.equal(dm.reply('你在哪'),WW.closeLines.empty.where[0]);
  dm.open({empty:false});
  assert.ok(WW.closeLines.IV.where.includes(dm.reply('你人呢')));
  assert.equal(dm.reply('为什么我不能退出'),WW.closeLines.IV.exit[0]);
  for(let i=0;i<4;i++)assert.ok(!dm.reply('某个私信').includes('私信'));
  assert.equal(dm.reply('为什么'),WW.closeLines.IV.ask[0]);
});
