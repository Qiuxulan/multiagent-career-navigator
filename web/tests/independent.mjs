import test from 'node:test';
import assert from 'node:assert/strict';
import {renderSectionHtml, buildExportDocument} from '../deliveries.js';

const evidence = {rows:[{id:'M1',location:'样本.md · 第 2 行',quote:'仅限本机的模拟材料<script>'}],
  calculations:[{id:'K1',title:'实收',method:'最新状态',result:'57 元',refs:['M1']}],
  notes:[],stats:{discovered:2000,indexed:2000,selected:1}};
const base = {title:'产物',lead:'结论',target:'<test>',next:'继续',checks:[['计算',true]],refs:['M1'],evidence};

test('Independent dossier keeps local excerpts on screen and excludes them from export',()=>{
  const section = {agent:'personal',independent:{...base,code:'P01',projects:[],skills:[],
    resume:[{scope:'分工',text:'简历内容',refs:['K1']}],interview:[]}};
  const html=renderSectionHtml(section);
  assert.match(html,/仅限本机的模拟材料&lt;script&gt;/);
  assert.match(html,/简历内容/);
  assert.doesNotMatch(html,/<test>/);
  const out=buildExportDocument({title:'个人',bodyHtml:renderSectionHtml(section,{isExport:true})});
  assert.doesNotMatch(out,/仅限本机/);
  assert.match(out,/57 元/);
  assert.match(out,/样本.md/);
});

test('Independent learning report shows minute allocations, conditions and safe links',()=>{
  const task={id:'A1',name:'去重',minutes:[15,75,30,60],gate:'核对金额',refs:['K1']};
  const section={independent:{...base,code:'L01',budget:{weeks:1,weekly:4,reserve_minutes:60,confirmed:[]},
    components:task.minutes,tasks:[task],schedule:[{week:1,work:180,slack:60,parts:[{id:'A1',minutes:180}]}],
    resources:[{url:'javascript:alert(1)',title:'资料'}],free:true,local:['样本.md']}};
  const html=renderSectionHtml(section);
  assert.match(html,/工作 3 小时　机动 1 小时/);
  assert.match(html,/实现 1 小时 15 分钟/);
  assert.match(html,/核对金额/);
  assert.doesNotMatch(html,/javascript:/);
});