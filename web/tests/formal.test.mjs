import test from 'node:test';
import assert from 'node:assert/strict';
import {renderOverviewHtml,buildExportDocument} from '../deliveries.js';

const report={formal:{title:'职业发展',pages:Array.from({length:4},(_,i)=>({
  title:'建议 '+(i+1),sections:[{title:'阶段成果',body:'用户材料 <img src=x onerror=alert(1)>'}]
})),sources:[{title:'原文',url:'https://example.org/test'},{title:'无效来源',url:'javascript:alert(1)'}]}};

test('formal export uses the composed pages and safely renders evidence',()=>{
  const bodyHtml=renderOverviewHtml(report,{isExport:true});
  const html=buildExportDocument({title:report.formal.title,bodyHtml});
  assert.equal((html.match(/<section class="sheet">/g)||[]).length,4);
  assert.match(html,/建议 4/);
  assert.match(html,/https:\/\/example.org\/test/);
  assert.doesNotMatch(html,/<img|javascript:/);
});

test('a failed composition cannot erase the original report',()=>{
  const html=renderOverviewHtml({status:'single_completed',sections:[],writing_error:'生成失败'});
  assert.equal(typeof html,'string');
  assert.doesNotMatch(html,/undefined/);
});

test('position and study links appear on the relevant page with the original budget',()=>{
  const pages=[
    {title:'岗位',sections:[{position:{title:'数据实习',url:'https://example.org/job',status:'需核对',stage:'实习',check:'核对到岗'},body:'数据分析'}]},
    {title:'预算',sections:[],practice:{project:'项目',tasks:[{name:'查询',minutes:[15,25,20,0]}],limit:2,net:60,buffer:15}},
    {title:'课程',sections:[],resources:[{title:'课程名称',url:'https://example.org/course',kind:'选读',focus:'SQL',intro:'查询入门',method:'练习 <img>',minutes:15},
      {title:'仓库',url:'javascript:alert()',project:true,method:'复现'}]}];
  const html=renderOverviewHtml({formal:{title:'准备计划',pages}},{isExport:true});
  const split=html.split('<section class="sheet">');
  assert.match(split[1],/href="https:\/\/example.org\/job"/);
  assert.match(split[2],/1 小时15 分钟|1 小时 15 分钟/);
  assert.match(split[3],/https:\/\/example.org\/course/);
  assert.match(split[3],/查询入门/);
  assert.match(split[3],/选读与学习共 15 分钟/);
  assert.doesNotMatch(html,/<img|javascript:/);
});

test('report hours, subtotals and remaining capacity use the original minutes',()=>{
  const practice={project:'实作',limit:24,net:1080,buffer:240,tasks:[
    {name:'实现',minutes:[60,720,120,60]}, {name:'核查',minutes:[0,15,75,30]}
  ]};
  const html=renderOverviewHtml({formal:{title:'规划',pages:[{title:'项目',sections:[],practice}]}});
  assert.match(html,/22 小时/);
  assert.match(html,/剩余 2 小时/);
  assert.match(html,/任务小计/);
  assert.match(html,/12h 15分/);
  assert.doesNotMatch(html,/>720<|净工时不一致/);
});

test('unresolved follow-ups retain prior work without advertising a new decision',()=>{
  const report={status:'turn_limit',decision_state:{published:false},
    comparison:{before:'工程',after:'工程'},
    edition:{problemDriven:true,checks:['尚未改选'],sources:[],conclusions:[{text:'原工程路线'}]}};
  for(const isExport of [true,false]){
    const html=renderOverviewHtml(report,{isExport});
    assert.match(html,/沿用上版/);
    assert.match(html,/原工程路线/);
    assert.doesNotMatch(html,/本次讨论结论/);
  }
});
