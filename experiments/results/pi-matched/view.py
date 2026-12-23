"""Generate a self-contained Chinese result viewer, shared charts and paired task explorer."""

import json
from report import calculate, HERE

TEMPLATE = """<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Pi 与 MiniAgent · SWE-Clar 同题评测</title>
<style>
*{box-sizing:border-box}body{margin:0;color:#173145;background:#f4f6f7;font:15px/1.7 system-ui,"Microsoft Yahei",sans-serif;font-variant-numeric:tabular-nums}
main,header>div{max-width:1120px;margin:auto;padding:28px 34px}header{color:white;background:#122d41;border-bottom:5px solid #35b4a6}
header small{color:#8be2d4;font-size:13px;letter-spacing:2px}h1{font-size:clamp(24px,3vw,36px);margin:10px 0 8px;line-height:1.4}h2{margin:24px 0 6px;font-size:22px}
p{margin:6px 0 14px}main{padding-top:8px}main p{color:#486175}section{overflow:auto;background:white;border:1px solid #dde5e7;border-radius:9px}
table{width:100%;border-collapse:collapse;white-space:nowrap}td,th{padding:10px 15px;text-align:right;border-bottom:1px solid #edf0f2}
th{font-size:13px;color:#516672;background:#e9eff1}td:first-child,th:first-child{text-align:left}tr:last-child td{border:0}tr:hover td{background:#f3faf9}
.bar{display:inline-block;vertical-align:middle;height:8px;border-radius:3px;width:85px;margin-right:10px;background:#edf1f4;overflow:hidden}.bar i{display:block;height:100%;background:#31658e}.pi i{background:#088479}
td.pi{font-weight:650;color:#076c63}.pos{color:#05685b}.neg{color:#ab4a16}
.controls{display:flex;gap:16px;flex-wrap:wrap;align-items:center;margin:12px 0}
select,input,button{padding:8px 11px;border:1px solid #9eafb6;background:white;font:inherit;border-radius:5px;color:#143449}
input{width:94px}button{cursor:pointer}button.active{background:#173b57;color:white}
.note{font-size:13px;color:#546b7b}#rows{max-height:505px}#rows th{position:sticky;top:0}
@media(max-width:740px){main,header>div{padding:16px}td,th{padding:9px} .bar{display:none}}
@media print{.controls, #rows,#tasktitle,#detailnote{display:none}section{break-inside:avoid}header{background:white;color:#173145}}
</style>
<header><div><small>SWE-CLAR　/　PYTHON WEB　/　49 道任务</small>
<h1>最多三轮澄清下的需求理解与代码验收</h1>
GPT-5.6 Luna · high　｜　单条提问最多 600 字符　｜　编码阶段禁用命令自测</div></header>
<main>
<h2>同一批任务，四种运行方式</h2>
<p>Pi 保留官方自由澄清策略。MiniAgent 0.6.6 分别采用自由澄清 G1、主流程优先 G2-W 和精简提问 G2-W+。每组覆盖同样的 249 个需求单元。</p>
<section><table><thead><tr><th>组别</th><th>理解分 CS（题数）</th><th>单元验收率 RU</th><th>整题通过 IS</th><th>平均获答轮数</th><th>三轮用尽</th></tr></thead><tbody id="overall"></tbody></table></section>
<p class="note">CS 与 RU 先在题内平均，再对题等权。CS 采用双方自动复核口径，整份答卷仍有争议时留空。IS 为全部必需验收通过的任务占比。</p>
<h2>未决评分对理解分的影响</h2>
<section><table><thead><tr><th>组别</th><th>共同题集 CS（题数）</th><th>49 题 CS 下界</th><th>49 题 CS 上界</th><th>未决题号</th></tr></thead><tbody id="bounds"></tbody></table></section>
<p class="note">共同题集只含四组都已定分的任务。上下界把每个未决单元分别取 0 或 1 后按 49 题平均，只描述缺项的影响。下表的配对区间则反映任务抽样的不确定性。</p>
<h2>同题差值与 95% 区间</h2>
<div class="controls" id="modes"></div>
<section><table><thead><tr><th>前组减后组</th><th>配对题数</th><th>均差（百分点）</th><th>95% 区间</th><th>前组胜 / 平 / 负</th></tr></thead><tbody id="effects"></tbody></table></section>
<p class="note">正值表示前组更高。对同一道题的两组分数求差，按题有放回重采样 10,000 次。区间跨零时，无法据此确定哪组更好。区间未校正多重比较。</p>
<h2 id="tasktitle">逐题查看</h2>
<div class="controls">
<label>与 Pi 比较　<select id="group"><option>G1</option><option selected>G2-W</option><option>G2-W+</option></select></label>
<label>整题结果　<select id="filter"><option>全部</option><option>仅 Pi 通过</option><option>仅 MiniAgent 通过</option><option>都通过</option><option>都未通过</option></select></label>
<label>题号　<input id="search" placeholder="如 026" maxlength="3"></label><span id="count"></span>
</div>
<section id="rows"><table><thead><tr><th>任务</th><th>理解分 CS</th><th>单元验收 RU</th><th>整题通过</th><th>获答轮数</th><th>客户回复字符</th></tr></thead><tbody id="tasks"></tbody></table></section>
<p id="detailnote" class="note">每个数据格均按 Pi / MiniAgent 排列。横线表示争议未决。回复字符数不能直接代表客户花费的时间。</p>
<h2>如何解释这组对照</h2>
<p>Pi-Matched 是受限条件下的外部基线。两边使用相同任务、模型标识、推理档位、提问上限与验收标准。保留的差异包括系统指令、工具接口、上下文保留、重试机制及运行时段。结果可比较两套系统的整体表现，不能单独估计其中一个因素的影响。</p>
<p class="note">Pi 使用 SWE-Clar 官方运行器的独立适配副本。MiniAgent 使用既有 0.6.6 记录。同一批任务已用于前期探索，每个条件保留一次有效交付。原论文全量 100 题的结果未纳入配对统计。</p>
</main>
<script>
const [summary,contrasts,data]=__DATA__;
const $=id=>document.getElementById(id), pct=x=>x==null?'—':(100*x).toFixed(2)+'%', delta=x=>(x>0?'+':'')+(100*x).toFixed(2);
function bar(x,pi){return '<span class="bar '+(pi?'pi':'')+'"><i style="width:'+pct(x)+'"></i></span>'+pct(x)}
function row(xs,cl=''){return '<tr>'+xs.map((v,i)=>'<td class="'+(i===0?cl:'')+'">'+v+'</td>').join('')+'</tr>'}
$('overall').innerHTML=summary.map((r,i)=>row([r.group,bar(r.cs,!i)+' ('+r.cs_n+')',bar(r.ru,!i),r.resolved+'/49　'+pct(r.is_rate),r.rounds.toFixed(2),r.full+'/49'],i?'':'pi')).join('');
$('bounds').innerHTML=summary.map((r,i)=>row([r.group,pct(r.common_cs)+' ('+r.common_n+')',pct(r.cs_min),pct(r.cs_max),r.excluded||'无'],i?'':'pi')).join('');
function mode(metric){
  $('modes').innerHTML=[['ru','单元验收率 RU'],['cs','理解分 CS'],['resolved','整题通过 IS']].map(([k,v])=>'<button class="'+(k===metric?'active':'')+'" data-k="'+k+'">'+v+'</button>').join('');
  $('modes').querySelectorAll('button').forEach(b=>b.onclick=()=>mode(b.dataset.k));
  $('effects').innerHTML=contrasts.filter(c=>c.metric===metric).map(c=>row([c.left+' − '+c.right,c.n,'<b class="'+(c.delta>0?'pos':'neg')+'">'+delta(c.delta)+'</b>',delta(c.lo)+' 至 '+delta(c.hi),[c.win,c.tie,c.loss].join(' / ')])).join('');
}
function update(){
 let rows=[];
 for(const [id,obj] of Object.entries(data)){
  let p=obj['Pi-Matched'],m=obj[$('group').value];
  if(!id.endsWith($('search').value))continue;
  let code=p.resolved?(m.resolved?3:1):(m.resolved?2:4);
  if($('filter').selectedIndex && $('filter').selectedIndex!==code)continue;
  let pair=fn=>[fn(p),fn(m)].join('　/　');
  rows.push(row([id.slice(-3),pair(x=>pct(x.cs)),pair(x=>x.ru_passed+'／'+x.ru_count),pair(x=>x.resolved?'通过':'未通过'),pair(x=>x.rounds),pair(x=>x.reply_chars)]));
 }
 $('count').textContent=rows.length+' 题'; $('tasks').innerHTML=rows.join('');$('rows').scrollTop=0
}
for(let id of ['search','group','filter'])$(id).oninput=update;
mode('cs');update();
</script></html>"""

if __name__ == "__main__":
    tasks, table, summary, contrasts = calculate()
    data = {t: {r["group"]: table[t, r["group"]] for r in summary} for t in tasks}
    payload = json.dumps([summary, contrasts, data], ensure_ascii=False, allow_nan=False).replace(
        "<", "\\u003c"
    )
    (HERE / "results.html").write_text(TEMPLATE.replace("__DATA__", payload), encoding="utf-8")
