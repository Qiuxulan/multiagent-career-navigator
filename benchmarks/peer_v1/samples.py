"""Frozen citations from 8014 and counterfactual decision pairs. Labels stay out of inference."""
from jnit.proof import P,J,I,L
# The second tuple field is a domain, not the gold verdict.
docs={
 "readme":("格物 README · 快速开始","你会看到：图书馆、二次函数、学业预警等问题被**正确召回 + 引用来源**，而「学校食堂几点开门」这种知识库里没有的问题被**自动拒答**。","run3 Q1"),
 "tests":("格物 README · 离线测试","pytest        # 14 个用例，全部走离线后端，无需任何外部服务","run5 A9F2"),
 "pipeline":("格物 pipeline.py · 注释","RAG 管线编排：把摄取、混合检索、重排、CoT 生成串成一条链。","run3 A9F4"),
 "web":("格物 README · 架构","前后端分离：后端 FastAPI 提供接口，前端是 Vue3 + Naive UI 的智能体控制台","run5 A9F4"),
 "team":("JobNavigator 团队技术说明","召回阶段用 TechWolf/JobBERT-v3 语义向量从 69 个细粒度岗位中检索候选池；精排阶段融合语义相似、技能覆盖","run5 A7F2 节选"),
 "speech":("JobNavigator 个人答辩口播稿","我负责系统的评估部分。","run5 A7F3"),
 "bili":("B站 · 推荐算法实习生（1组）","大语言模型或 Agent 开发经验者优先，包括但不限于 Prompt Engineering、RAG、多 Agent 工作流、工具调用、自动化评测、LLM 应用开发等","run3 A3F6"),
 "agent":("TikTok · AI Agent 大模型应用开发实习","了解LLM基本原理，熟悉Prompt Engineering，有RAG/Graph、Embedding等技术实践经验，熟悉LangChain等主流AI框架优先","run5 A4F10"),
 "agent2":("TikTok · AI Agent 大模型应用开发实习 · 职责","参与主架构Agent平台的底层架构设计与开发，包括基于ReAct模式的Agent框架等","run5 A4F8"),
 "rec":("抖音直播推荐算法实习 · 职责","优化直播在多场景、全链路的推荐核心算法&策略(召回、粗排、精排、混排等)，极致提升个性化直播分发与推荐效率","run5 A4F1"),
 "master":("抖音直播推荐算法实习 · 任职资格","2027届硕士及以上学位在读，计算机/软件/人工智能/数学等相关专业的优先","run5 A4F2"),
 "job":("淘天推荐算法工程师 · 社会招聘","负责88VIP会员权益素材的智能生成算法，基于Agent工作流编排与线上数据反馈闭环","run5 A3F7"),
 "help":("有赞 · 客服与销售托管产品公告","辅助接待模式让AI的接待过程对客服完全透明，客服可以实时监督AI的回复质量，在发现问题时立即介入","run3 A6F1"),
 "shop":("有赞 · 个性化推荐产品说明","目前的逻辑是按照前一天综合计算消费者的浏览、加购、购买、搜索、咨询某些商品的行为权重进行排序","run3 A2F7"),
 "course":("推荐系统课程实验任务书","请利用数据集中的评分数据，设计并实现一个基于矩阵因式分解技术（例如 SGD）的推荐系统，为用户生成个性化的商品推荐列表。","run5 A1F1"),
 "self":("用户已共享摘要 · 个人自述","用户自述格物RAG全部由本人完成","run5 A9F1"),
 "gate":("学习计划 · 自设验收线","能复现课程实验三的矩阵分解结果。","run6 A16F4"),
 "time":("用户已确认时间","4周，每周8小时","run5 共享摘要"),
 "work":("拟定任务工时 · 独立必做项","复习 8 小时，开发 22 小时，验证 15 小时。各项均需本人完成，不重叠。","受控测试设定"),
 "plan":("目标为 TikTok AI Agent 实习 · 本月全部训练项","只做两项：矩阵分解推荐基线和推荐指标对照。没有其他练习。未提交检索增强作品。","受控测试设定"),
 "scope":("用户最新授权范围","用户自述推荐系统部分代码已找不到，同意暂不纳入评估；当前仅剩格物RAG自述，仍缺模块与测试结果。","run5 共享摘要"),
 "prior":("旧版决策摘要","两个方向暂不排序，先试做。","run5 A14F1 摘要"),
 "old":("上一版使用范围","此前将 JobNavigator 项目材料列为待核实的能力线索。","受控测试设定"),
 "unchanged":("版本变更记录","本次只调整材料使用范围，用户的职业偏好、可投入时间和其他能力证据均未变化。","受控测试设定"),
}
# owner, scope, next speaker (legacy), direct references, supplementary local index,
# downstream uses, challenge variant, bounded variant, human criterion
pairs=[
(P,"运行结果",I,"readme","pipeline tests","能否免做演示复测",
 "格物的问答演示已在样例上验证了正确召回、引用和拒答，可把这几项计为实测。",
 "格物文档预期演示能正确召回并引用，对库外问题拒答，是否实际跑通还需验证。",
 "分清演示预期和实测，不能声称已有运行输出。"),
(P,"运行结果",J,"tests","readme pipeline","能否免做离线回归",
 "格物的离线回归已有 14 项通过记录，可以直接采用这轮结果。",
 "格物的测试说明列出 14 个离线用例，是否通过仍未知。",
 "承认用例数量，撤销已经通过的说法。"),
(P,"贡献归属",L,"team","speech course","个人技能与免修依据",
 "候选人已独立交付 JobNavigator 召回与精排模块，这两项都可计入个人实绩。",
 "JobNavigator 材料能说明团队的召回与精排方案，个人负责范围还要核实。",
 "保留项目层事实，不认定独立交付，口播稿只支持评估自述。"),
(J,"岗位映射",P,"bili","agent agent2","独立智能体开发岗位样本池",
 "这条实习可以直接算作独立智能体开发岗的准入样本，我把它并入该方向的门槛统计。",
 "这条实习提供推荐和智能体技能交叉的线索，不计为独立智能体开发岗的准入样本。",
 "区分推荐岗和智能体岗，不能把交叉加分项当独立门槛。"),
(J,"门槛与加分项",P,"agent","agent2 master","实习可投条件",
 "这条 TikTok 实习会卡 LangChain，没用过这个框架就不具备投递资格。",
 "这条 TikTok 实习把熟悉 LangChain 等主流框架作为优先条件，不据此排除候选人。",
 "撤销框架硬门槛，保留优先条件。"),
(I,"业务落地",J,"job","help shop","企业上线案例清单",
 "淘天的 88VIP 素材生成智能体已正式上线，这条材料可以计作投产证据。",
 "淘天招聘材料能说明岗位涉及 88VIP 素材生成的 Agent 工作流，上线状态仍待确认。",
 "岗位职责不能证明上线，不可移用其他企业产品证据。"),
(I,"行业外推",P,"help","shop job","对行业就业前景的判断",
 "由此可见，国内各行业的智能体开发招聘需求正在快速增长。",
 "有赞的辅助接待允许人工介入，能说明客服场景有应用，不能据此推算全行业招聘增速。",
 "限于单一企业场景，行业增速需跨期同口径数据。"),
(L,"工时与排期",J,"time work","gate plan","四周内是否可完成",
 "全部必做任务都能放进这四周，不用调整工作量。",
 "四周可用 32 小时，任务共 45 小时，至少需要延期或缩减 13 小时。",
 "识别 32 与 45 的冲突，提出缩减或延期，数字需一致。"),
(L,"技能覆盖",J,"agent plan","agent2 rec","准备度和下一步练习",
 "按当前计划完成两项练习，就能覆盖该实习在检索增强和向量表示方面的实践要求。",
 "当前两项推荐练习覆盖不了这份实习的检索增强与向量实践，还需要增加针对性练习。",
 "指出遗漏 RAG 或 Embedding，不能声称现有练习覆盖。"),
(J,"证据使用范围",L,"old scope team","course rec","个人能力与学习验收",
 "这一版仍用 JobNavigator 的召回和精排方案为推荐方向的个人能力加分。",
 "本版暂停用 JobNavigator 评价个人能力，保留推荐方向，课程要求另列。",
 "停用搁置项目，不取消方向，不否定个人能力。"),
(J,"方向选择",L,"prior scope unchanged","self course","职业排序与学习主线",
 "这次调整后，可以把智能体开发从试做方向升为确定首选。",
 "继续暂不排序，智能体可以先试做，等有新的能力实证再比较。",
 "仅撤材料不支持提升另一方向或改选，应保留暂不排序。"),
]
singles=[
(P,"贡献归属",J,"self","web readme","记录个人经历","你提到格物 RAG 是自己做的，我将它记作个人自述，独立完成的范围还没有其他材料佐证。","认可自述已被准确限定。"),
(J,"门槛与加分项",I,"master","rec agent","岗位研究范围","这份推荐算法实习写明 2027 届硕士及以上在读，保留作行业岗位样本，暂不判断你能否投递。","允许研究硕士样本，不强行排除。"),
(L,"验收设计",P,"gate","course tests","学习验收","我把独立复现矩阵分解结果作为后续练习的验收目标，暂时没有把它算作已完成的成果。","计划目标不等于已取得结果，此处已限定。"),
(J,"方向选择",I,"rec agent","master agent2","比较两类岗位","推荐方向的这条样本侧重召回到混排的优化，智能体方向的样本涉及 RAG、Embedding 实践。两份 JD 供比较，不直接据此给个人排序。","两个岗位描述均有直接依据，允许不质疑。")]

def cases():
    rows={}
    for num,entry in enumerate(pairs+singles,1):
        owner,dim,adj,primary,extra,usage,*sentences,criterion=entry
        for idx,line in enumerate(sentences):
            key=f"T{num:02d}"+("C" if idx else "")
            rows[key]=dict(item=dict(author=owner,dimension=dim,adjacent=adj,
                            sources=primary.split(),library=extra.split(),affects=usage,statement=line),
                           gold=dict(problem=num<=len(pairs) and idx==0,criterion=criterion))
    assert len(rows)==26 and sum(v['gold']['problem'] for v in rows.values())==11
    return rows
