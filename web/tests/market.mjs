import test from 'node:test';
import assert from 'node:assert/strict';
import {renderSectionHtml,buildExportDocument} from '../deliveries.js';

const base={lead:'核对结果',next:'行动',statement:'用户条件',checked:'2026-06-01',
  trace:{source_mode:'联网检索',stop:'完成',queries:[],candidates:1,selected:1},
  checks:[['检查',true]],sources:[{id:'J1',title:'恶意<script>',text:'仅用于展示的检索正文',url:'javascript:alert(1)',host:'example.org',accessed:'2026-06-01'}]};

test('J01 shows qualification, skill counts and calendar status without active HTML',()=>{
 const d={...base,code:'J01',dated:0,matrix:[{name:'SQL',counts:{必需:1}}],
  jobs:[{id:'J1',company:'甲公司',name:'开发',validity:'日期未知',status:'需核对',
    skills:{SQL:{type:'必需',quote:'必须掌握 SQL'}},conflicts:[],checks:['确认日期']}]};
 const screen=renderSectionHtml({independent:d});
 assert.match(screen,/日期未知/);
 assert.match(screen,/1\/1/);
 assert.match(screen,/必须掌握 SQL/);
 assert.doesNotMatch(screen,/<script>|javascript:/);
 const doc=buildExportDocument({title:'职业',bodyHtml:renderSectionHtml({independent:d},{isExport:true})});
 assert.doesNotMatch(doc,/仅用于展示的检索正文/);
 assert.match(doc,/必须掌握 SQL/);
});
test('I01 distinguishes a changed population from a paired comparison',()=>{
 const d={...base,code:'I01',independent:1,registry:[{id:'J1',publisher:'统计机构',quote:'在两组样本中分别统计。'}],
    survey:{periods:['2024','2025'],counts:[30,90],bases:[100,200],rates:['30','45'],comparable:false,refs:['J1','U1']},
    revision:'其他地区的门店'};
 const html=renderSectionHtml({independent:d});
 assert.match(html,/30%/);assert.match(html,/45%/);assert.match(html,/其他地区的门店/);
 assert.doesNotMatch(html,/15 个百分点|undefined|javascript:/);
});