"""Parse study availability once for initial plans, follow-ups and clarification."""
import re
import unicodedata

NUM = r"(?:\d{1,4}(?:\.\d+)?|[零一二三四五六七八九十两]{1,3}|半)"
PERIOD = re.compile(
    rf"(?<![\d.第每])(?<!每个)(?P<n>{NUM})\s*个?(?P<half>半)?\s*"
    r"(?P<unit>年|季度|个月|星期|周|天|月)(?P<tail>半)?(?![日号级届薪])"
)
FREQUENCY = r"每个?星期|每个?礼拜|每个?周|一周|周均|每天|每日|一天|日均|工作日|周末"
EFFORT = re.compile(
    rf"(?P<freq>{FREQUENCY})\s*(?P<gap>[^\d。！？，,；;\n]{{0,22}}?)"
    rf"(?P<n>{NUM})\s*个?(?P<half>半)?\s*(?P<unit>小时|钟头|分钟|hours?|hrs?|h|min)(?P<tail>半)?"
    rf"(?:\s*(?P<minutes>{NUM})\s*分钟)?", re.I)
RANGE = r"(?:\d|[一二三四五六七八九十])\s*(?:到|至|[-~—–])\s*$"
INTERVAL = re.compile(rf"({NUM})\s*(?:到|至|[-~—–])\s*({NUM})(?=\s*个?(?:月|年|季度|星期|周|天|小时|分钟|h\b))",re.I)


def number(text):
    if not text:
        return 0
    if text == "半":
        return .5
    if text.isascii():
        return float(text)
    digits = "零一二三四五六七八九"
    a, ten, b = text.replace("两", "二").partition("十")
    if ten:
        return (digits.find(a) if a else 1)*10 + (digits.find(b) if b else 0)
    return digits.find(a) if len(a) == 1 else -1


def duration(part, m):
    before, after = part[:m.start()], part[m.end():]
    unit = m['unit']
    # A start date or contract length does not allocate study time.
    if re.match(r"(?:之?内|后|左右|以后|之内|以内)?(?:就|最早|才能|可以|可|能|正式|开始|来|去|接受|的)*(?:到岗|入职|出勤|在岗|实习(?!准备|规划))",after):
        return
    # Retrospective experience and file vintages are not preparation windows.
    if re.match(r"(?:的)?(?:文件夹|材料|资料|经历|作业|课程记录|项目记录|学习记录|项目经历|时间里我)",after):
        return
    if re.match(r"(?:里|以来|期间)?(?:我|本人|自己)?(?:曾经|之前|已经|主要|一共|总共|都|也|陆续|一直|分别)*(?:学了|做了|参加过|学过|接触过|完成了|积累了|做过|参与过|接触了|上过|参加了)",after):
        return
    if before.endswith("这") and unit in ("年","月","个月") and not re.search("接下来|未来|计划|准备|打算|希望|将要|安排|每周",part):
        return
    if re.search(RANGE, before) or re.match(r"前|以前|以来|级|届|经验|工作经验|以上经验|的?(?:实习|工作|科研|开发)经[验历]", after):
        return
    if re.match(r"(?:以上|左右|的)?[^,。]{0,6}(?:经验|经历|工龄)", after):
        return
    if re.search(r"过去|去年|此前|之前|曾经|做过|学了|实习了|工作了|已经学|近$", before[-10:]):
        return
    if re.search(r"(?:连续实习|实习期?|到岗|出勤|工作经验|学制|工龄|在岗|课程时长|工作年限|任职)\s*(?:至少|要求|需要|满|为|了)?\s*$", before):
        return
    if re.match(r"的?(?:实习(?!准备|规划)|出勤|工作经历|行业|趋势|前景|市场|就业形势|薪资)", after):
        return
    if unit in ("周", "星期") and re.match(r"[一二三四五六日天]",after):
        return
    if unit == "月" and "个" not in m[0] and m['n'] != '半':
        return  # calendar month
    if unit == "天" and re.search(r"每周|出勤|到岗|工作日|月$", before):
        return
    if unit == "年" and re.search(r"发展|前景|趋势|潜力|行业|市场|技术变化",after[:12]) and not re.search("学习|投入|准备|每周",after[:12]):
        return
    amount = number(m['n']) + .5 * bool(m['half'] or m['tail'])
    weeks = int(amount * {"年":52,"季度":13,"个月":52/12,"月":52/12,
                          "周":1,"星期":1,"天":1/7}[unit])
    if 1 <= weeks <= 260:
        return weeks


def split_availability(text):
    """A daily rate followed by a weekend exception is not two weekly rates."""
    pairs=list(EFFORT.finditer(text))
    for a,b in zip(pairs,pairs[1:]):
        if a["freq"] not in ("每天","每日","日均","工作日") or b["freq"]!="周末":continue
        if a["freq"]=="工作日" and not re.search("每天|每日|一天|各",a["gap"]):continue
        if re.search(r"[。！？\n；]|之前|假设|改为|改成|只有周末",text[a.end():b.start()]):continue
        if re.search("实习|上课|通勤|睡眠|上班|到岗",a["gap"]+b["gap"]):continue
        if re.search("每|一天|各|共|总计|合计|加起来|一共|两天",b["gap"]):continue
        if re.search(r"(每周|一周|周均).{0,10}?\d+\s*小时",text[b.end():]):continue
        def hours(e):
            n=number(e['n'])+.5*bool(e['half'] or e['tail'])
            return n/60 if e["unit"].lower() in ("分钟","min") else n+number(e["minutes"])/60
        work,weekend=hours(a),hours(b)
        if 0<work<=24 and 0<weekend<=24:
            return dict(total=work*5+weekend,daily=work*5+2*weekend,weekend=weekend)
    return None


def time_reply(text,question):
    """Bare numbers have units only inside a matching clarification."""
    m=re.fullmatch(r"("+NUM+r")\s*个?[。！!]?",text)
    if not m:return text
    if re.search("每周|一周|周均",question) and "小时" in question and not re.search("几周|多少周",question):
        return f"每周{m[1]}小时"
    if re.search("几周|多少周",question) and "小时" not in question:
        return m[1]+"周"
    return text


def budget(goal, previous=None):
    previous = previous or {}
    values = {k: previous.get(k, default) for k, default in
              (("weeks",6), ("weekly",8), ("reserve",20))}
    confirmed = set(previous.get("confirmed", []))
    text = unicodedata.normalize("NFKC", goal)
    text = re.sub(r"第\s*(?:\d+|[一二三四五六七八九十两]+)\s*(?:个)?(?:星期|周)", "该周", text)
    text = INTERVAL.sub(lambda m: min(m.groups(), key=number), text)
    # “最近” can describe the past. Treat it as availability only with future intent.
    text = re.sub(rf"最近(?={NUM}\s*(?:周|星期|个月)[，,\s]*每周.{{0,5}}(?:可以|可用|能用|能投入|打算|准备|计划))",
                  "接下来",text)
    # Keep a stated rate distinct from a total or the duration of an internship.
    text = re.sub(r"(?:每周|每星期|一周)(?:学习|学|有|安排)?\s*([1-7一二两三四五六七])\s*天\s*,?\s*(?:每天|每日|一天)",
                  r"每周\1天每天", text)
    text = re.sub(rf"({NUM})\s*(小时|分钟|h)\s*/\s*(周|天)", r"每\3\1\2", text, flags=re.I)
    # A compact pair such as 8周×6小时 denotes a weekly rate. A stated total does not.
    text = re.sub(rf"(?<!每)({NUM})\s*周[\s,×x*]*(?={NUM}\s*个?(?:小时|h\b))",
                  r"\1周,每周", text, flags=re.I)
    # Normalize unambiguous weekend overrides. Do not turn an ambiguous
    # weekend into a replacement weekly cap or a confirmed assumption.
    if split_availability(text):
        text=re.sub(r"(?:工作日)?(?:每天|每日|日均)[^。；！？\n]*?周末[^。；！？\n]*?(?:小时|分钟|钟头|hrs?|h\b)", "",text)
    text=re.sub(r"(?<!工作日)(?<!周末)(每天|每日|日均)(?=[^。；！？\n]{1,30}周末)",r"工作日\1",text)
    split_week = {}
    for part in re.split(r"[。!?！？;；,，\n]", text):
        if not re.search("工作日|周末", part):
            split_week.clear()
        schedule = re.search(r"每周([1-7一二两三四五六七])天每天", part)
        if schedule:
            part = part.replace(schedule[0], "每天", 1)
        efforts = list(EFFORT.finditer(part))
        for m in PERIOD.finditer(part):
            if any(e.start() <= m.start() < e.end() for e in efforts):
                continue
            weeks = duration(part, m)
            if weeks:
                values['weeks'] = weeks
                confirmed.add('weeks')
        for e in efforts:
            if re.search(r"到岗|出勤|工作时长|实习|睡眠|上班|通勤|工时要求|上课|工资|工作(?!日)",e['gap']):
                continue
            if re.search(RANGE,part[:e.start('n')]) or re.match(r"[-~至到]",part[e.end():]):
                continue
            amount = number(e['n']) + .5 * bool(e['half'] or e['tail'])
            if e['unit'].lower() in ('分钟','min'):
                amount /= 60
            elif e['minutes']:
                amount += number(e['minutes']) / 60
            days = {'每天':7,'每日':7,'一天':7,'日均':7}.get(e['freq'],1)
            if e['freq'] in ('工作日','周末'):
                if re.search("每天|每日|一天|各",e['gap']):
                    days = 5 if e['freq']=='工作日' else 2
                split_week[e['freq']] = amount * days
                amount, days = sum(split_week.values()), 1
            if schedule and e['freq'] == '每天':
                days = number(schedule[1])
            if 0 < amount*days <= 168:
                values['weekly'] = round(amount*days, 6)
                confirmed.add('weekly')
        for reserve in re.finditer(rf"(?:缓冲|预留)[^\d]{{0,5}}?({NUM})\s*%",part):
            if 0 <= number(reserve[1]) <= 100:
                values['reserve'] = number(reserve[1])
                confirmed.add('reserve')
    values['confirmed'] = sorted(confirmed)
    values['available'] = round(values['weeks'] * values['weekly'], 2)
    return values
