import test from 'node:test';
import assert from 'node:assert/strict';
import {progressView} from '../js/panel.js';

test('the progress log distinguishes model dispatch, direct rules and fallback', () => {
  const feedback=['llm','rules','fallback'].map((mode,i)=>({
    id:'M'+i,text:'测试',source:'群聊',kind:'question',status:'已收到',
    routing:{mode,owner:'行业分析',enabled:true,eligible:mode!=='rules',tokens:i?0:608,seconds:3.234},
  }));
  const {log}=progressView({id:'abc',goal:'查看行业',turns:[],feedback});
  for(const label of ['模型分派','608 Token','3.23 秒','明确指令','规则接管'])assert.ok(log.join('').includes(label),label);
});
