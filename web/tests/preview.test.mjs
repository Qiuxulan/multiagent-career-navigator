import test from 'node:test';
import assert from 'node:assert/strict';
import {progressView} from '../js/panel.js';
import {dossier} from '../js/dossier.js';

test('keeps every historical step, separates requests and escapes input',()=>{
  const a=Array.from({length:28},(_,i)=>({turn:i+1,role:'职业匹配',answer:'旧记录'+i}));
  const run={context:[{role:'用户',answer:'首段'},...a],goal:'<script>',turns:[
    {turn:29,role:'行业分析',metrics:{actor:{searches:2}},artifact:{event:'u',search_trace:{selected:0,queries:[{query:'<script>',error:'failure'}]}}}
  ],feedback:[{id:'u',kind:'lookup',source:'群聊',target:'行业分析',text:'找资料',routing:{mode:'llm'}}]};
  const v=progressView(run),html=v.log.join('');
  assert.equal(v.count,29);
  assert.equal(v.rounds,2);
  assert.equal((html.match(/progress-section/g)||[]).length,2);
  assert.equal((html.match(/progress-event/g)||[]).length,1);
  assert.match(html,/旧记录27/);
  assert.match(html,/联网 2 次/);
  assert.match(html,/筛入 0 页/);
  assert.doesNotMatch(html,/<script>/);
});
test('export includes linked evidence and work without internal identifiers in visible copy',()=>{
  const html=dossier({revision:1,edition:{plan:{valid:false},choice:'数据分析',checks:['补充信息'],notes:[],proofs:[],extra:[],focus:['A1F1'],
    compare:[],opinions:[],sources:[{role:'职业匹配',id:'A1F1',text:'要求 SQL',title:'JD',link:'https://example.com',quote:'熟悉 SQL'}]}});
  assert.match(html,/熟悉 SQL/);
  assert.match(html,/href="#ref-1"/);
  assert.match(html,/阶段性评估/);
  assert.doesNotMatch(html,/undefined/);
});
