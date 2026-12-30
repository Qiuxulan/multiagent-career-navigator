import test from 'node:test';
import assert from 'node:assert/strict';
import {transcript} from '../js/thread.js';
import {progressView} from '../js/panel.js';

test('keeps chat, referenced artifacts and older report when step numbers restart',()=>{
  const ev={id:'U1',source:'群聊',target:'个人分析',text:'查一下我的原文'};
  const t={role:'个人分析',turn:1,answer:'a',discussion_turn:1,dispatch:{event:'U1'}};
  const a={id:'a',goal:'问题一',turns:[t],feedback:[ev],has_report:true,revision:1};
  const b={id:'b',parent_id:'a',goal:'问题二',turns:[{...t,answer:'b',dispatch:{event:'U2'}}],
    feedback:[ev,{id:'U2',source:'群聊',target:'个人分析',text:'问题二'}],context:[],historySegments:[a]};
  const parts=transcript(b);
  assert.deepEqual(parts.filter(p=>p.kind==='user').map(p=>p.text),['问题一','@个人分析 查一下我的原文','@个人分析 问题二']);
  assert.deepEqual(parts.filter(p=>p.turn).map(p=>p.turn.requestId),['a','b']);
  assert.deepEqual(parts.filter(p=>p.report).map(p=>p.report),['a']);
  assert.equal(progressView(b).count,2);
  assert.equal(new Set(parts.map(p=>p.key)).size,parts.length);
});
