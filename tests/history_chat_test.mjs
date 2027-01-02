import {test} from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';
const WW={};
vm.runInNewContext(fs.readFileSync(new URL('../mogents/history_chat.js',import.meta.url),'utf8'),{window:{WW}});
test('倒过来的直播间只按玩家此刻的话选回应',()=>{
  for(const [text,kind] of [
    ['你是谁？','who'],['在啊','here'],['怎么是我的直播间','host'],['我又没开直播啊','host'],
    ['你在哪儿','chair'],['能不能别盯着我了','eyes'],['还在下雨吗？','rain'],
    ['我下播了','bye'],['听得见吗？','mic'],['在自习。','other'],
  ])assert.equal(WW.historyIntent(text),kind,text);
});
