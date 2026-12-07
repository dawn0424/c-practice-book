#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""C 练习本 —— 本地小应用后端（只监听本机 127.0.0.1）"""

import os
import re
import sys
import json
import time
import base64
import shutil
import socket
import calendar
import threading
import subprocess
import datetime
import webbrowser
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs

IS_WIN = (os.name == 'nt')

BASE = os.path.dirname(os.path.abspath(__file__))
# 练习文件放在工具自己的“我的练习”目录里，整个文件夹可以搬到任何地方
ROOT = os.path.join(BASE, '我的练习')
CACHE = os.path.join(BASE, '缓存')
TRASH = os.path.join(BASE, '回收站')
HTML = os.path.join(BASE, '界面.html')
DATA = os.path.join(BASE, '数据.json')
PET_DIR = os.path.join(BASE, '宠物照片')

for _d in (CACHE, TRASH, PET_DIR, ROOT):
    os.makedirs(_d, exist_ok=True)

# 第一次运行（比如刚从 GitHub 克隆下来）时，自动建好数据文件
if not os.path.exists(DATA):
    try:
        with open(DATA, 'w', encoding='utf-8') as _fh:
            json.dump({'files': {}, 'daily': {}, 'topics': [],
                       'goal': 3, 'pet': {}}, _fh,
                      ensure_ascii=False, indent=1)
    except OSError:
        pass


def find_compiler():
    """找一个能用的 C 编译器，Mac 用 clang/gcc，Windows 用 gcc/clang/tcc"""
    names = (['gcc', 'clang', 'cc'] if not IS_WIN
             else ['gcc', 'clang', 'tcc', 'cl'])
    for n in names:
        p = shutil.which(n)
        if p:
            return p
    return None


CC = find_compiler()

NO_CC_MSG = (
    '这台电脑上没找到 C 编译器，所以编不了。\n\n'
    + ('Windows：装一个 MinGW-w64（推荐用 MSYS2 装，或者直接下载 w64devkit 解压后把 bin 目录加进 PATH），\n'
       '装完关掉本窗口重新打开就行。\n'
       '检查方法：打开命令提示符，输入 gcc --version 能看到版本号就对了。'
       if IS_WIN else
       'macOS：打开「终端」，粘贴下面这行回车，等它装完（约几百 MB）：\n\n'
       '    xcode-select --install\n\n'
       '装完关掉本窗口重新打开就行。\n'
       '检查方法：终端输入 clang --version 能看到版本号就对了。')
)

# 编译运行串行化，避免多个请求同时抢占；同时记录当前状态好让界面感知
_run_lock = threading.Lock()
_running = {'busy': False, 'since': 0, 'name': ''}


def cc_argv(src, out):
    """不同编译器/平台的命令行参数略有差别"""
    if not CC:
        return None
    args = [CC]
    if os.path.basename(CC).lower().startswith('cl'):
        # MSVC
        return [CC, '/nologo', '/utf-8', '/W3', src, '/Fe:' + out]
    args += ['-Wall', '-Wextra', '-std=c11', src, '-o', out]
    return args

# 编译/运行串行化，避免多个请求同时抢占；同时记录当前状态好让界面感知
_run_lock = threading.Lock()
_running = {'busy': False, 'since': 0, 'name': ''}


# ---------------- 数据读写 ----------------

def _blank():
    return {'files': {}, 'daily': {}, 'topics': [], 'goal': 3, 'pet': {}}


PET_DEFAULT = {
    'name': '小练',
    'photo': '',
    'born': '',
    'last_fed': '',
    'fed_days': [],
    'food': 0,
    'gone': False,
    'gone_since': '',
    'total_fed': 0,
    'best_streak': 0,
}

FOOD_PER_DAY = 1      # 每次运行打卡得 1 份粮
ESCAPE_DAYS = 7       # 连续 7 天没喂就离家


def pet_state(d):
    p = d.get('pet')
    if not isinstance(p, dict):
        p = {}
    out = dict(PET_DEFAULT)
    out.update({k: v for k, v in p.items() if k in PET_DEFAULT})
    today = datetime.date.today()

    if not out['born']:
        out['born'] = today.isoformat()

    # 计算最近一次喂食距今几天
    last = out.get('last_fed') or ''
    if last:
        try:
            last_d = datetime.date.fromisoformat(last)
        except ValueError:
            last_d = today
            out['last_fed'] = today.isoformat()
    else:
        last_d = None

    # 没喂食的日子从出生日或上次喂食日算起
    if last_d:
        days_unfed = (today - last_d).days
    else:
        try:
            born_d = datetime.date.fromisoformat(out['born'])
        except ValueError:
            born_d = today
        days_unfed = (today - born_d).days

    # 离家判断（只在有喂食记录的宠物身上生效，避免新建即离家）
    if out['total_fed'] > 0 and days_unfed >= ESCAPE_DAYS:
        out['gone'] = True
        if not out['gone_since']:
            out['gone_since'] = (last_d + datetime.timedelta(days=ESCAPE_DAYS)).isoformat() \
                if last_d else today.isoformat()
    elif out['gone'] and days_unfed < ESCAPE_DAYS:
        out['gone'] = False
        out['gone_since'] = ''

    # 濒危提醒
    out['days_unfed'] = max(0, days_unfed)
    out['days_left'] = max(0, ESCAPE_DAYS - days_unfed) if out['total_fed'] > 0 else ESCAPE_DAYS
    out['escaped_threshold'] = ESCAPE_DAYS
    out['mood'] = pet_mood(out, days_unfed)
    return out


def pet_mood(p, days_unfed):
    if p.get('gone'):
        return {'key': 'gone', 'text': '离家出走了', 'face': '🏠'}
    if p.get('total_fed', 0) == 0:
        return {'key': 'new', 'text': '等着你喂第一口', 'face': '🐣'}
    if days_unfed <= 0:
        return {'key': 'happy', 'text': '吃饱了，很满足', 'face': '😺'}
    if days_unfed == 1:
        return {'key': 'ok', 'text': '还行，有点饿', 'face': '😐'}
    if days_unfed <= 3:
        return {'key': 'hungry', 'text': '肚子叫了', 'face': '😿'}
    if days_unfed <= 5:
        return {'key': 'sad', 'text': '很难过，想你了', 'face': '😢'}
    return {'key': 'critical', 'text': '快撑不住了，快喂我', 'face': '🥺'}


def add_food(d, n=1):
    """打卡得粮"""
    p = d.get('pet')
    if not isinstance(p, dict):
        p = dict(PET_DEFAULT)
    p['food'] = int(p.get('food') or 0) + n
    d['pet'] = p


def feed_pet(d, amount=1):
    p = d.get('pet')
    if not isinstance(p, dict):
        p = dict(PET_DEFAULT)
    food = int(p.get('food') or 0)
    if food < amount:
        return False, '粮不够了，先去打卡赚粮'
    today = datetime.date.today().isoformat()
    p['food'] = food - amount
    p['last_fed'] = today
    p['total_fed'] = int(p.get('total_fed') or 0) + 1
    fed = p.get('fed_days')
    if not isinstance(fed, list):
        fed = []
    if today not in fed:
        fed.append(today)
    p['fed_days'] = fed[-400:]
    p['gone'] = False
    p['gone_since'] = ''
    if not p.get('born'):
        p['born'] = today
    d['pet'] = p
    return True, '喂饱了'


def load_data():
    try:
        with open(DATA, 'r', encoding='utf-8') as fh:
            d = json.load(fh)
        if not isinstance(d, dict):
            return _blank()
    except Exception:
        return _blank()
    for k, v in _blank().items():
        d.setdefault(k, v)
    if not isinstance(d.get('files'), dict):
        d['files'] = {}
    if not isinstance(d.get('daily'), dict):
        d['daily'] = {}
    if not isinstance(d.get('topics'), list):
        d['topics'] = []
    return d


def save_data(d):
    try:
        tmp = DATA + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as fh:
            json.dump(d, fh, ensure_ascii=False, indent=1)
        os.replace(tmp, DATA)
    except Exception:
        pass


def file_meta(d, name):
    m = d['files'].get(name)
    if not isinstance(m, dict):
        m = {}
    return {
        'title': m.get('title') or '',
        'topics': [t for t in (m.get('topics') or []) if isinstance(t, str) and t.strip()],
        'note': m.get('note') or '',
        'done': bool(m.get('done')),
        'runs': int(m.get('runs') or 0),
        'last_run': m.get('last_run') or '',
        'parent': m.get('parent') or '',
        'problem': m.get('problem') or '',
        'difficulty': int(m.get('difficulty') or 0),
    }


def bump_daily(d, n=1):
    k = datetime.date.today().isoformat()
    d['daily'][k] = int(d['daily'].get(k, 0)) + n


# ---------------- 文件工具 ----------------

def safe_path(name):
    name = (name or '').strip()
    if not name or name.startswith('.'):
        raise ValueError('文件名不能为空，也不能用点开头')
    if '/' in name or '\\' in name:
        raise ValueError('文件名里不能有斜杠')
    if not name.endswith('.c'):
        name += '.c'
    p = os.path.abspath(os.path.join(ROOT, name))
    if os.path.dirname(p) != os.path.abspath(ROOT):
        raise ValueError('文件名不合法')
    return p


def _count_lines(path):
    try:
        with open(path, 'r', encoding='utf-8', errors='replace') as fh:
            return fh.read().count('\n') + 1
    except Exception:
        return 0


def list_files():
    d = load_data()
    items = []
    try:
        names = os.listdir(ROOT)
    except OSError:
        return items, d
    for n in names:
        if not n.endswith('.c'):
            continue
        p = os.path.join(ROOT, n)
        if not os.path.isfile(p):
            continue
        try:
            st = os.stat(p)
        except OSError:
            continue
        m = file_meta(d, n)
        items.append({
            'name': n,
            'title': m['title'],
            'topics': m['topics'],
            'done': m['done'],
            'parent': m['parent'],
            'difficulty': m['difficulty'],
            'size': st.st_size,
            'lines': _count_lines(p),
            'mtime': st.st_mtime,
            'mtime_text': datetime.datetime.fromtimestamp(st.st_mtime).strftime('%m-%d %H:%M'),
            'runs': m['runs'],
            'last_run': m['last_run'],
        })
    # 先按时间排出主题目的顺序，加练题再挂到所属主题目后面
    stems = [x for x in items if not x['parent']]
    kids = [x for x in items if x['parent']]
    stems.sort(key=lambda x: (not x['done'], -x['mtime']))
    ordered = []
    used = set()
    for s in stems:
        ordered.append(s)
        used.add(s['name'])
        for k in kids:
            if k['parent'] == s['name']:
                ordered.append(k)
                used.add(k['name'])
    # 归属的目标已不存在的孤儿题，按时间排在最后
    orphans = [x for x in items if x['name'] not in used]
    orphans.sort(key=lambda x: -x['mtime'])
    ordered.extend(orphans)
    return ordered, d


def all_topics(d, items):
    """全局知识点 = 手动添加的 + 文件里用到的"""
    seen = []
    for t in d.get('topics') or []:
        if isinstance(t, str) and t.strip() and t.strip() not in seen:
            seen.append(t.strip())
    for it in items:
        for t in it['topics']:
            if t not in seen:
                seen.append(t)
    return seen


# ---------------- 同类加练：出题引擎 ----------------

def _run_ref(code, stdin_text, timeout=8):
    """把参考代码跑一遍，拿到真实输出。失败或输出为空都返回 None"""
    tmp_src = os.path.join(CACHE, '_gen_ref.c')
    tmp_exe = os.path.join(CACHE, exe_name('_gen_ref'))
    try:
        with open(tmp_src, 'w', encoding='utf-8', newline='\n') as fh:
            fh.write(code)
        av = cc_argv(tmp_src, tmp_exe)
        if not av:
            return None
        cp = subprocess.run(av, capture_output=True, text=True, timeout=40)
        if cp.returncode != 0:
            return None
        rp = subprocess.run([tmp_exe], input=stdin_text,
                            capture_output=True, text=True, timeout=timeout)
        if rp.returncode != 0:
            return None
        out = (rp.stdout or '').rstrip('\n')
        # 没有输出说明输入格式和程序对不上，不能当作标准答案
        if not out.strip():
            return None
        return out
    except Exception:
        return None
    finally:
        for p in (tmp_src, tmp_exe):
            try:
                if os.path.exists(p):
                    os.remove(p)
            except OSError:
                pass


def detect_kind(code, title='', note=''):
    """从代码里嗅出题目属于哪一类。先匹配强特征，再退到宽泛特征"""
    c = code or ''
    hay = (c + ' ' + (title or '') + ' ' + (note or '')).lower()

    # 二维数组：声明里带行列两个维度的方括号
    has2d = bool(re.search(r'\w+\s*\[\s*[A-Za-z_]\w*\s*\]\s*\[\s*[A-Za-z_]\w*\s*\]', c)) or \
            bool(re.search(r'\w+\s*\[\s*\d+\s*\]\s*\[\s*\d+\s*\]', c))

    for kw in ('扫雷', 'mine', 'minefield', '雷区'):
        if kw in hay:
            return 'matrix_2d'
    if has2d and re.search(r'i\s*\+\s*j|反对角线|对角|螺旋|斜', hay):
        return 'matrix_diag'
    if has2d:
        return 'matrix_2d'
    if re.search(r'scanf\s*\([^)]*%\d*d\s+%\d*d', c):
        return 'two_ints'
    if 'scanf' in c and re.search(r'float|double', c):
        return 'float_calc'
    if re.search(r'for\s*\([^;]*;[^;]*;[^)]*\)\s*\{[^}]*for\s*\(', c, re.S) and \
       re.search(r'printf\s*\(\s*"[^"]*%\d*d', c):
        return 'grid_print'
    if 'scanf' in c:
        return 'single_int'
    return 'generic'


KIND_LABEL = {
    'matrix_2d': '二维数组 / 矩阵处理',
    'matrix_diag': '二维数组 / 规律填充',
    'two_ints': '输入处理 / 简单运算',
    'float_calc': '浮点数计算',
    'grid_print': '循环嵌套 / 图形输出',
    'single_int': '循环 / 单输入问题',
    'generic': '综合编程',
}


def gen_variants(name, code, title, topics, difficulty, n=3):
    """生成同类变式题。样例答案由参考解真的跑出来，编不出来就明说"""
    kind = detect_kind(code, title)
    stem_title = title or os.path.splitext(name)[0]
    diff = difficulty or 1
    need = max(1, min(5, int(n or 3)))
    out = []

    def pick_cases(pool):
        """按档位优选出题输入，数量不够时按从易到难补齐"""
        if diff <= 1:
            rank = pool
        elif diff == 2:
            rank = pool[1:] + pool[:1]
        else:
            rank = pool[-1:] + pool[:-1]
        res = rank[:need]
        for c in pool:
            if len(res) >= need:
                break
            if c not in res:
                res.append(c)
        while len(res) < need:
            res.append(pool[-1])
        return res

    def add(t, desc, inp, ans, hint, extra_topic=''):
        out.append({
            'title': t,
            'kind': KIND_LABEL.get(kind, '综合编程'),
            'statement': desc,
            'input': inp,
            'sample_in': inp,
            'sample_out': ans,
            'verified': ans is not None,
            'hint': hint,
            'topics': [x for x in ([extra_topic] if extra_topic else []) if x],
            'difficulty': diff,
            'based_on': stem_title,
        })

    if kind == 'matrix_diag':
        # 同一个参考代码，换输入就是天然的同类题
        pool = [('2', '热身：最小规模，先把规律看明白'),
                ('3', '小规模：手推一遍每条对角线'),
                ('5', '中等：注意边界下标'),
                ('6', '中等偏上：检查循环边界'),
                ('8', '大规模：确认数组装得下'),
                ('9', '大规模：容易越界'),
                ('12', '接近上限：注意栈空间')]
        for i, (inp, tag) in enumerate(pick_cases(pool), 1):
            ans = _run_ref(code, inp + '\n')
            add('%s · 变式%d（n=%s）' % (stem_title, i, inp),
                '输入整数 n，按题目规则输出 n×n 的结果矩阵。\n%s\n\n要求：自己写一遍，不要照抄原题代码。' % tag,
                inp, ans, '先在纸上把 n=3 的每一条对角线编号，再看方向规律。',
                '二维数组')

    elif kind == 'matrix_2d':
        # 推断是否从 1 开始、是否有坐标查询
        one_based = bool(re.search(r'for\s*\(\s*\w+\s*=\s*1\s*;', code or ''))
        start = 1 if one_based else 0
        has_query = bool(re.search(r'scanf\s*\([^)]*%\d*d\s+%\d*d', code or ''))

        def build(n, seed=0):
            """按 n×n 生成一份输入。seed 不同则雷的位置不同"""
            lines = []
            for i in range(n):
                row = []
                for j in range(n):
                    # 用 seed 打散 1 的位置，保证每道题数据不同
                    v = (i * 7 + j * 3 + seed * 5 + (i * j + seed)) % 5
                    row.append('1' if v == 1 else '0')
                lines.append(' '.join(row))
            inp = '\n'.join(lines)
            if has_query:
                q = max(1, min(3, n))
                qs = []
                for k in range(q):
                    qs.append('%d %d' % (start + ((k + seed) % n),
                                         start + ((k * 2 + seed) % n)))
                inp += '\n%d\n' % q + '\n'.join(qs)
            return inp + '\n'

        # 探测程序能正确吃下的规模：从大到小试，优先用大尺寸
        probe = [9, 8, 7, 6, 5, 4, 3, 2]
        if diff <= 1:
            probe = [5, 6, 4, 7, 3, 8, 9, 2]
        if diff >= 3:
            probe = [9, 8, 7, 6, 5, 4, 3, 2]
        best_n = 0
        for n in probe:
            if _run_ref(code, build(n, 0)) is not None:
                best_n = n
                break

        if best_n:
            # 同一规模、不同数据，每题都是独立的
            made_here = 0
            for seed in range(0, need * 3):
                if made_here >= need:
                    break
                inp = build(best_n, seed)
                ans = _run_ref(code, inp)
                if ans is None:
                    continue
                made_here += 1
                add('%s · 变式%d（%d×%d）' % (stem_title, made_here, best_n, best_n),
                    '按原题的输入格式读入一个 %d×%d 的二维数组，'
                    '用同样的规则处理并输出。\n\n'
                    '注意：把数组尺寸换成可配置的，别在代码里写死常量。' % (best_n, best_n),
                    inp, ans,
                    '先把读入部分写对（两层循环），再考虑怎么按题目要求处理每个格子。',
                    '二维数组')

        if not out:
            add('%s · 同类加练' % stem_title,
                '保留原题的输入输出格式，但要求程序能自适应读到的行列数，'
                '而不是写死固定尺寸。\n'
                '（这题没法自动算出标准答案，样例答案留空，请自己验证。）',
                '', None,
                '把数组开大一点（多留边），循环上界用读进来的变量。',
                '二维数组')

    elif kind == 'minesweeper':
        pool = [('2 2\n*\n.', '最小规模：单个雷'),
                ('3 3\n.*.\n...\n*..', '多个雷'),
                ('4 4\n....\n.*..\n..*.\n....', '雷在中间，边界要处理'),
                ('5 5\n*....\n.....\n..*..\n.....\n....*', '规模更大，四个角都有雷'),
                ('6 6\n.*...*\n......\n..*...\n......\n*...*.\n......', '大规模：注意 8 邻域')]
        for i, (inp, tag) in enumerate(pick_cases(pool), 1):
            ans = _run_ref(code, inp + '\n')
            add('%s · 变式%d' % (stem_title, i),
                '输入雷区行数与列数，接着输入雷区布局（* 是雷，. 是空地）。\n'
                '输出每个格子周围 8 格内的雷数，雷本身输出 *。\n%s' % tag,
                inp, ans, '给数组多开一圈边界，就不用写一堆 if 判断越界。',
                '二维数组')

    elif kind == 'two_ints':
        pool = [('3 4', '正整数，结果好算'),
                ('7 3', '普通情况'),
                ('12 5', '数值更大'),
                ('100 7', '大数，注意溢出'),
                ('-8 3', '含负数，注意取模方向')]
        for i, (inp, tag) in enumerate(pick_cases(pool), 1):
            ans = _run_ref(code, inp + '\n')
            add('%s · 变式%d' % (stem_title, i),
                '读入两个整数，按题目同样的规则做运算并输出结果。\n%s' % tag,
                inp, ans, '注意整数除法是截断取整，负数方向容易错。',
                '')

    elif kind == 'grid_print':
        pool = [('2', '最小行数，先把形状看出来'),
                ('3', '小规模'),
                ('6', '中等规模'),
                ('9', '大规模，注意每行宽度变化')]
        for i, (inp, tag) in enumerate(pick_cases(pool), 1):
            ans = _run_ref(code, inp + '\n')
            add('%s · 变式%d（n=%s）' % (stem_title, i, inp),
                '输入整数 n，输出对应规律的图形或表格。\n%s' % tag,
                inp, ans, '先确定外层循环管行、内层管列，再决定每行打几个字符。',
                '循环嵌套')

    elif kind == 'single_int':
        pool = [('3', '小数值'), ('5', '普通规模'), ('12', '数值增大'),
                ('20', '大规模，考虑效率'), ('50', '接近上限')]
        for i, (inp, tag) in enumerate(pick_cases(pool), 1):
            ans = _run_ref(code, inp + '\n')
            add('%s · 变式%d（输入 %s）' % (stem_title, i, inp),
                '输入一个整数，按题目同样的规则计算并输出。\n%s' % tag,
                inp, ans, '先想清楚循环从哪开始、到哪结束，别写错边界。',
                '循环')

    elif kind == 'float_calc':
        pool = [('2.5 3.5', '简单小数'),
                ('1.5 4.25', '位数不同'),
                ('0.1 0.2', '浮点误差，注意输出格式')]
        for i, (inp, tag) in enumerate(pick_cases(pool), 1):
            ans = _run_ref(code, inp + '\n')
            add('%s · 变式%d' % (stem_title, i),
                '读入两个小数，按题目同样的规则计算并输出。\n%s' % tag,
                inp, ans, 'printf 的精度格式要和题目要求对齐。', '浮点数')

    else:
        # 兜底：不给编造的样例答案，明确标注未验证
        add('%s · 同类加练' % stem_title,
            '把原题重新实现一遍，但要求：\n'
            '1. 不看原代码，只看题目描述独立写；\n'
            '2. 把主逻辑抽成一个单独的函数；\n'
            '3. 自己加两组测试数据验证结果。',
            '', None,
            '卡住时先写出输入输出的格式，再一点点补中间的步骤。',
            '')

    # 补上前缀知识点
    for v in out:
        for t in (topics or []):
            if t and t not in v['topics']:
                v['topics'].append(t)
        v['topics'] = v['topics'][:4]
    return out[:max(1, n)]


def slug_title(t):
    t = re.sub(r'[\\/:*?"<>|\s·]+', '_', t or '')
    return t[:24] or '练习'


def next_free(base):
    p = os.path.join(ROOT, base + '.c')
    if not os.path.exists(p):
        return base
    i = 2
    while os.path.exists(os.path.join(ROOT, '%s_%d.c' % (base, i))):
        i += 1
    return '%s_%d' % (base, i)

HOLIDAY_CACHE = {}


def heatmap(d):
    daily = d.get('daily') or {}
    today = datetime.date.today()
    start = today - datetime.timedelta(days=364)
    # 让每一列从周日开始
    start -= datetime.timedelta(days=(start.weekday() + 1) % 7)

    days = []
    cur = start
    while cur <= today:
        k = cur.isoformat()
        days.append({'d': k, 'n': int(daily.get(k, 0))})
        cur += datetime.timedelta(days=1)

    # 统计
    total = sum(int(v) for v in daily.values() if isinstance(v, (int, float)))
    active = sum(1 for v in daily.values() if int(v) > 0)
    streak = 0
    probe = today
    # 今天没做题时，从昨天开始算连续
    if int(daily.get(today.isoformat(), 0)) == 0:
        probe = today - datetime.timedelta(days=1)
    while True:
        if int(daily.get(probe.isoformat(), 0)) > 0:
            streak += 1
            probe -= datetime.timedelta(days=1)
        else:
            break
        if streak > 4000:
            break

    month_marks = []
    last_month = None
    for i, day in enumerate(days):
        dt = datetime.date.fromisoformat(day['d'])
        if dt.month != last_month:
            last_month = dt.month
            month_marks.append({'index': i, 'label': '%d月' % dt.month})

    return {
        'days': days,
        'today': today.isoformat(),
        'total': total,
        'active_days': active,
        'streak': streak,
        'goal': int(d.get('goal') or 3),
        'month_marks': month_marks,
    }


# ---------------- 编译运行 ----------------

def run_code(name, code, stdin_text):
    path = safe_path(name)
    code = (code or '').replace('\r\n', '\n')

    # 安全保护：绝不用空内容覆盖已有文件
    old = ''
    if os.path.exists(path):
        try:
            with open(path, 'r', encoding='utf-8', errors='replace') as fh:
                old = fh.read()
        except OSError:
            old = ''
    if not code.strip() and old.strip():
        return {
            'ok': False, 'phase': 'compile',
            'compile_output': ('编辑器里现在是空的。为了不覆盖你已经写好的代码，'
                               '这次没有保存，也没有编译。\n'
                               '如果确实想清空这个文件，请在编辑器里手动删空后点「保存」。'),
            'run_output': '', 'elapsed': 0,
        }
    if code != old:
        with open(path, 'w', encoding='utf-8', newline='\n') as fh:
            fh.write(code)

    stem = os.path.splitext(os.path.basename(path))[0]
    exe = os.path.join(CACHE, exe_name(stem))
    if os.path.exists(exe):
        try:
            os.remove(exe)
        except OSError:
            pass

    t0 = time.time()
    try:
        av = cc_argv(os.path.basename(path), exe)
        if not av:
            return {
                'ok': False, 'phase': 'compile',
                'compile_output': NO_CC_MSG,
                'run_output': '', 'elapsed': 0,
            }
        cp = subprocess.run(
            av,
            cwd=ROOT, capture_output=True, text=True, timeout=60,
        )
    except FileNotFoundError:
        return {
            'ok': False, 'phase': 'compile',
            'compile_output': '找不到 clang 编译器。请在终端运行 xcode-select --install 安装命令行工具。',
            'run_output': '', 'elapsed': 0,
        }
    except subprocess.TimeoutExpired:
        return {
            'ok': False, 'phase': 'compile',
            'compile_output': '编译超过 60 秒还没结束，已停止。',
            'run_output': '', 'elapsed': 60,
        }

    compile_output = (cp.stdout or '') + (cp.stderr or '')
    if cp.returncode != 0:
        return {
            'ok': False, 'phase': 'compile',
            'compile_output': compile_output or '编译失败，但没有输出信息。',
            'run_output': '',
            'elapsed': round(time.time() - t0, 2),
        }

    try:
        rp = subprocess.run([exe], cwd=ROOT, input=(stdin_text or ''),
                            capture_output=True, text=True, timeout=10)
        out = rp.stdout or ''
        err = rp.stderr or ''
        if err:
            out = out + ('\n' if out else '') + err
        _record_run(name)
        return {
            'ok': True, 'phase': 'run',
            'compile_output': compile_output,
            'run_output': out if out else '（程序运行了，但没有任何输出）',
            'exit_code': rp.returncode,
            'elapsed': round(time.time() - t0, 2),
        }
    except subprocess.TimeoutExpired as e:
        part = ''
        if e.stdout:
            part = e.stdout.decode('utf-8', 'replace') if isinstance(e.stdout, bytes) else e.stdout
        _record_run(name)
        return {
            'ok': False, 'phase': 'timeout',
            'compile_output': compile_output,
            'run_output': (part + '\n' if part else '') + '运行超过 10 秒，已强行停止。多半是死循环，或者程序卡在等输入。',
            'elapsed': round(time.time() - t0, 2),
        }


def run_scratch(code, stdin_text):
    """草稿本：编译运行一小段代码。只用临时文件，不写用户目录、不计打卡"""
    src = os.path.join(CACHE, '_scratch.c')
    exe = os.path.join(CACHE, exe_name('_scratch'))
    for pth in (src, exe):
        try:
            if os.path.exists(pth):
                os.remove(pth)
        except OSError:
            pass

    try:
        with open(src, 'w', encoding='utf-8', newline='\n') as fh:
            fh.write(code)
    except OSError as e:
        return {'ok': False, 'phase': 'compile',
                'compile_output': '草稿写不进临时文件：%s' % e,
                'run_output': '', 'elapsed': 0}

    t0 = time.time()
    av = cc_argv('_scratch.c', exe)
    if not av:
        return {'ok': False, 'phase': 'compile',
                'compile_output': NO_CC_MSG,
                'run_output': '', 'elapsed': 0}
    try:
        cp = subprocess.run(
            av,
            cwd=CACHE, capture_output=True, text=True, timeout=60,
        )
    except FileNotFoundError:
        return {'ok': False, 'phase': 'compile',
                'compile_output': '找不到 clang 编译器。请在终端运行 xcode-select --install',
                'run_output': '', 'elapsed': 0}
    except subprocess.TimeoutExpired:
        return {'ok': False, 'phase': 'compile',
                'compile_output': '草稿编译超过 60 秒还没结束，已停止。',
                'run_output': '', 'elapsed': 60}

    cout = (cp.stdout or '') + (cp.stderr or '')
    # 报错里的 _scratch.c 换成「草稿」，别让人以为要去找这个文件
    cout = cout.replace('_scratch.c', '草稿')

    if cp.returncode != 0:
        return {'ok': False, 'phase': 'compile',
                'compile_output': cout or '编译失败，但没有输出信息。',
                'run_output': '', 'elapsed': round(time.time() - t0, 2)}

    try:
        rp = subprocess.run([exe], cwd=CACHE, input=(stdin_text or ''),
                            capture_output=True, text=True, timeout=10)
        out = rp.stdout or ''
        err = rp.stderr or ''
        if err:
            out = out + ('\n' if out else '') + err
        return {'ok': True, 'phase': 'run',
                'compile_output': cout,
                'run_output': out if out else '（程序跑完了，但没有任何输出）',
                'exit_code': rp.returncode,
                'elapsed': round(time.time() - t0, 2)}
    except subprocess.TimeoutExpired as e:
        part = ''
        if e.stdout:
            part = e.stdout.decode('utf-8', 'replace') if isinstance(e.stdout, bytes) else e.stdout
        return {'ok': False, 'phase': 'timeout',
                'compile_output': cout,
                'run_output': (part + '\n' if part else '') +
                              '草稿运行超过 10 秒，已强行停止。多半是死循环。',
                'elapsed': round(time.time() - t0, 2)}
    finally:
        for pth in (src, exe):
            try:
                if os.path.exists(pth):
                    os.remove(pth)
            except OSError:
                pass


def exe_name(stem):
    """Windows 下编译出的程序必须带 .exe"""
    return stem + ('.exe' if IS_WIN else '')


def run_binary(path, stdin_text, timeout=10):
    """跑编译好的程序，把标准输出和错误合并返回"""
    rp = subprocess.run([path], input=(stdin_text or ''),
                        capture_output=True, text=True, timeout=timeout)
    out = rp.stdout or ''
    err = rp.stderr or ''
    if err:
        out = out + ('\n' if out else '') + err
    return out, rp.returncode


def _record_run(name):
    d = load_data()
    m = file_meta(d, name)
    m['runs'] = m['runs'] + 1
    m['last_run'] = datetime.datetime.now().strftime('%m-%d %H:%M')
    d['files'][name] = m
    bump_daily(d, 1)
    add_food(d, FOOD_PER_DAY)
    save_data(d)


TEMPLATE = """#include <stdio.h>

int main(void)
{
    

    return 0;
}
"""


# ---------------- HTTP 服务 ----------------

class Handler(BaseHTTPRequestHandler):
    server_version = 'CPracticeBook/2.0'

    def log_message(self, fmt, *args):
        pass

    def _read_json(self):
        try:
            n = int(self.headers.get('Content-Length') or 0)
        except (TypeError, ValueError):
            n = 0
        if n <= 0:
            return {}
        try:
            return json.loads(self.rfile.read(n).decode('utf-8'))
        except Exception:
            return {}

    def _send(self, data, ctype, code=200):
        self.send_response(code)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(data)

    def _json(self, obj, code=200):
        self._send(json.dumps(obj, ensure_ascii=False).encode('utf-8'),
                   'application/json; charset=utf-8', code)

    def do_GET(self):
        u = urlparse(self.path)
        p = u.path

        if p in ('/', '/index.html'):
            try:
                with open(HTML, 'r', encoding='utf-8') as fh:
                    body = fh.read()
            except OSError:
                body = '<h1>界面文件 界面.html 缺失</h1>'
            self._send(body.encode('utf-8'), 'text/html; charset=utf-8')
            return

        if p == '/api/list':
            files, d = list_files()
            q = parse_qs(u.query)
            if (q.get('full') or ['0'])[0] == '1':
                for it in files:
                    pth = os.path.join(ROOT, it['name'])
                    try:
                        if os.path.getsize(pth) <= 200 * 1024:
                            with open(pth, 'r', encoding='utf-8', errors='replace') as fh:
                                it['code'] = fh.read()
                        else:
                            it['code'] = ''
                    except OSError:
                        it['code'] = ''
                    it['meta'] = file_meta(d, it['name'])
            self._json({'ok': True, 'files': files, 'root': ROOT,
                        'topics': all_topics(d, files)})
            return

        if p == '/api/file':
            q = parse_qs(u.query)
            name = (q.get('name') or [''])[0]
            try:
                path = safe_path(name)
                with open(path, 'r', encoding='utf-8', errors='replace') as fh:
                    code = fh.read()
                d = load_data()
                base = os.path.basename(path)
                self._json({'ok': True, 'name': base, 'code': code,
                            'meta': file_meta(d, base)})
            except Exception as e:
                self._json({'ok': False, 'error': str(e)}, 400)
            return

        if p == '/api/heatmap':
            self._json({'ok': True, **heatmap(load_data())})
            return

        if p == '/api/pet':
            d = load_data()
            pst = pet_state(d)
            if pst != d.get('pet'):
                d['pet'] = pst
                save_data(d)
            self._json({'ok': True, 'pet': pst})
            return

        if p.startswith('/petpic/'):
            fn = os.path.basename(p[len('/petpic/'):])
            fp = os.path.join(PET_DIR, fn)
            if not fn or not os.path.isfile(fp):
                self._json({'ok': False, 'error': '没有这张照片'}, 404)
                return
            ext = os.path.splitext(fn)[1].lower()
            ct = {'.png': 'image/png', '.jpg': 'image/jpeg',
                  '.jpeg': 'image/jpeg', '.gif': 'image/gif',
                  '.webp': 'image/webp'}.get(ext, 'application/octet-stream')
            try:
                with open(fp, 'rb') as fh:
                    data = fh.read()
                self.send_response(200)
                self.send_header('Content-Type', ct)
                self.send_header('Content-Length', str(len(data)))
                self.send_header('Cache-Control', 'max-age=60')
                self.end_headers()
                self.wfile.write(data)
            except OSError:
                self._json({'ok': False, 'error': '读取失败'}, 500)
            return

        self._json({'ok': False, 'error': '没有这个地址'}, 404)

    def do_POST(self):
        p = urlparse(self.path).path
        body = self._read_json()
        try:
            if p == '/api/save':
                path = safe_path(body.get('name'))
                new_code = (body.get('code') or '').replace('\r\n', '\n')
                old_code = ''
                if os.path.exists(path):
                    try:
                        with open(path, 'r', encoding='utf-8', errors='replace') as fh:
                            old_code = fh.read()
                    except OSError:
                        old_code = ''
                if not new_code.strip() and old_code.strip():
                    self._json({'ok': False,
                                'error': '编辑器里是空的，为了不误删已有代码，这次没有保存。'}, 400)
                    return
                with open(path, 'w', encoding='utf-8', newline='\n') as fh:
                    fh.write(new_code)
                files, d = list_files()
                self._json({'ok': True, 'files': files, 'topics': all_topics(d, files)})
                return

            if p == '/api/new':
                path = safe_path(body.get('name'))
                if os.path.exists(path):
                    self._json({'ok': False, 'error': '已经有同名文件了，换个名字'}, 400)
                    return
                with open(path, 'w', encoding='utf-8', newline='\n') as fh:
                    fh.write(TEMPLATE)
                base = os.path.basename(path)
                d = load_data()
                d['files'][base] = file_meta(d, base)
                d['files'][base]['title'] = os.path.splitext(base)[0]
                save_data(d)
                files, d = list_files()
                self._json({'ok': True, 'name': base, 'code': TEMPLATE,
                            'meta': file_meta(d, base),
                            'files': files, 'topics': all_topics(d, files)})
                return

            if p == '/api/delete':
                path = safe_path(body.get('name'))
                base = os.path.basename(path)
                if not os.path.exists(path):
                    self._json({'ok': False, 'error': '文件已经不在了'}, 400)
                    return
                stamp = datetime.datetime.now().strftime('%Y%m%d_%H%M%S')
                target = os.path.join(TRASH, '%s_%s' % (stamp, base))
                shutil.move(path, target)
                d = load_data()
                d['files'].pop(base, None)
                save_data(d)
                files, d = list_files()
                self._json({'ok': True, 'files': files, 'topics': all_topics(d, files)})
                return

            if p == '/api/meta':
                name = os.path.basename(safe_path(body.get('name')))
                d = load_data()
                m = file_meta(d, name)
                if 'title' in body:
                    m['title'] = str(body.get('title') or '').strip()[:80]
                if 'note' in body:
                    m['note'] = str(body.get('note') or '')[:20000]
                if 'topics' in body:
                    ts = body.get('topics')
                    if isinstance(ts, str):
                        ts = re.split(r'[,，、\s]+', ts)
                    out = []
                    for t in (ts or []):
                        t = str(t).strip()[:20]
                        if t and t not in out:
                            out.append(t)
                    m['topics'] = out[:8]
                    for t in m['topics']:
                        if t not in d['topics']:
                            d['topics'].append(t)
                if 'done' in body:
                    m['done'] = bool(body.get('done'))
                if 'problem' in body:
                    m['problem'] = str(body.get('problem') or '')[:20000]
                if 'difficulty' in body:
                    try:
                        m['difficulty'] = max(1, min(3, int(body.get('difficulty') or 1)))
                    except (TypeError, ValueError):
                        m['difficulty'] = 1
                d['files'][name] = m
                save_data(d)
                files, d = list_files()
                self._json({'ok': True, 'meta': file_meta(d, name),
                            'files': files, 'topics': all_topics(d, files)})
                return

            if p == '/api/topic':
                # 新增 / 删除全局知识点
                t = str(body.get('topic') or '').strip()[:20]
                act = body.get('action') or 'add'
                d = load_data()
                if act == 'add' and t:
                    if t not in d['topics']:
                        d['topics'].append(t)
                elif act == 'del' and t:
                    d['topics'] = [x for x in d['topics'] if x != t]
                    for k, m in d['files'].items():
                        if isinstance(m, dict) and isinstance(m.get('topics'), list):
                            m['topics'] = [x for x in m['topics'] if x != t]
                save_data(d)
                files, d = list_files()
                self._json({'ok': True, 'files': files, 'topics': all_topics(d, files)})
                return

            if p == '/api/goal':
                try:
                    g = max(1, min(50, int(body.get('goal') or 3)))
                except (TypeError, ValueError):
                    g = 3
                d = load_data()
                d['goal'] = g
                save_data(d)
                self._json({'ok': True, 'goal': g})
                return

            if p == '/api/scratch':
                code = (body.get('code') or '').replace('\r\n', '\n')
                if not code.strip():
                    self._json({'ok': False, 'phase': 'compile',
                                'compile_output': '草稿是空的，没什么可跑的。',
                                'run_output': '', 'elapsed': 0})
                    return
                if not _run_lock.acquire(blocking=False):
                    waited = round(time.time() - _running['since'], 1)
                    self._json({
                        'ok': False, 'phase': 'busy', 'compile_output': '',
                        'run_output': '有程序正在编译或运行（已 %s 秒）。等它结束再跑草稿。'
                                      % waited,
                        'elapsed': waited, 'busy': True,
                    })
                    return
                _running['busy'] = True
                _running['since'] = time.time()
                _running['name'] = '草稿本'
                try:
                    res = run_scratch(code, body.get('stdin') or '')
                finally:
                    _running['busy'] = False
                    _running['name'] = ''
                    _run_lock.release()
                self._json(res)
                return

            if p == '/api/run':
                # 如果正有别的请求在编译，直接告知，不要让用户干等
                if not _run_lock.acquire(blocking=False):
                    waited = round(time.time() - _running['since'], 1)
                    self._json({
                        'ok': False, 'phase': 'busy',
                        'compile_output': '',
                        'run_output': '上一个程序还在编译或运行中（已 %s 秒，%s）。\n'
                                      '等它结束再点运行就好。如果是死循环，最多 10 秒会自动停。'
                                      % (waited, _running['name'] or '未知'),
                        'elapsed': waited, 'busy': True,
                    })
                    return
                _running['busy'] = True
                _running['since'] = time.time()
                _running['name'] = body.get('name') or ''
                try:
                    res = run_code(body.get('name'), body.get('code') or '',
                                   body.get('stdin') or '')
                finally:
                    _running['busy'] = False
                    _running['name'] = ''
                    _run_lock.release()
                files, d = list_files()
                res['files'] = files
                res['topics'] = all_topics(d, files)
                self._json(res)
                return

            if p == '/api/status':
                self._json({
                    'ok': True,
                    'busy': _running['busy'],
                    'waited': round(time.time() - _running['since'], 1) if _running['busy'] else 0,
                    'name': _running['name'],
                })
                return

            if p == '/api/gen':
                try:
                    nm = os.path.basename(safe_path(body.get('name')))
                except ValueError as e:
                    self._json({'ok': False, 'error': str(e)}, 400)
                    return
                code = body.get('code')
                if not isinstance(code, str):
                    fp = os.path.join(ROOT, nm)
                    code = ''
                    if os.path.isfile(fp):
                        try:
                            with open(fp, 'r', encoding='utf-8', errors='replace') as fh:
                                code = fh.read()
                        except OSError:
                            code = ''
                d = load_data()
                m = file_meta(d, nm)
                try:
                    n = max(1, min(5, int(body.get('count') or 3)))
                except (TypeError, ValueError):
                    n = 3
                try:
                    diff = max(1, min(3, int(body.get('difficulty') or m['difficulty'] or 1)))
                except (TypeError, ValueError):
                    diff = 1
                items = gen_variants(nm, code, m['title'], m['topics'], diff, n)
                self._json({'ok': True, 'variants': items,
                            'kind': items[0]['kind'] if items else '',
                            'parent': nm})
                return

            if p == '/api/gen/create':
                try:
                    parent = os.path.basename(safe_path(body.get('parent')))
                except ValueError as e:
                    self._json({'ok': False, 'error': str(e)}, 400)
                    return
                d = load_data()
                made = []
                for v in (body.get('variants') or []):
                    if not isinstance(v, dict):
                        continue
                    base = slug_title(v.get('title') or '加练')
                    nm = next_free(base) + '.c'
                    fp = os.path.join(ROOT, nm)
                    stem = '/* ===== 同类加练：%s =====\n' \
                           '   %s\n' \
                           '   输入样例：%s\n' \
                           '   期望输出：%s\n' \
                           '   自己写完再对答案。\n*/\n\n' % (
                               (v.get('title') or '').replace('*/', ''),
                               (v.get('statement') or '').replace('*/', '').replace('\n', '\n   '),
                               (v.get('sample_in') or '(无)').replace('\n', ' ⏎ '),
                               (v.get('sample_out') or '(待自己验证)').replace('\n', ' ⏎ '))
                    with open(fp, 'w', encoding='utf-8', newline='\n') as fh:
                        fh.write(stem + TEMPLATE)
                    md = {
                        'title': v.get('title') or base,
                        'topics': v.get('topics') or [],
                        'note': v.get('statement') or '',
                        'done': False,
                        'runs': 0,
                        'last_run': '',
                        'parent': parent,
                        'problem': v.get('statement') or '',
                        'difficulty': int(v.get('difficulty') or 1),
                    }
                    d['files'][nm] = md
                    for t in md['topics']:
                        if t and t not in d['topics']:
                            d['topics'].append(t)
                    made.append(nm)
                save_data(d)
                files, d2 = list_files()
                self._json({'ok': True, 'created': made, 'files': files,
                            'topics': all_topics(d2, files)})
                return

            if p == '/api/detach':
                nm = os.path.basename(safe_path(body.get('name')))
                d = load_data()
                m = file_meta(d, nm)
                m['parent'] = ''
                d['files'][nm] = m
                save_data(d)
                files, d2 = list_files()
                self._json({'ok': True, 'files': files, 'topics': all_topics(d2, files)})
                return

            if p == '/api/pet/feed':
                d = load_data()
                try:
                    amt = max(1, min(5, int(body.get('amount') or 1)))
                except (TypeError, ValueError):
                    amt = 1
                ok, msg = feed_pet(d, amt)
                if not ok:
                    self._json({'ok': False, 'error': msg, 'pet': pet_state(d)}, 400)
                    return
                d['pet'] = pet_state(d)
                save_data(d)
                self._json({'ok': True, 'msg': msg, 'pet': d['pet']})
                return

            if p == '/api/pet/name':
                d = load_data()
                name = str(body.get('name') or '').strip()[:12]
                if not name:
                    self._json({'ok': False, 'error': '名字不能为空'}, 400)
                    return
                pst = pet_state(d)
                pst['name'] = name
                d['pet'] = pst
                save_data(d)
                self._json({'ok': True, 'pet': pst})
                return

            if p == '/api/pet/photo':
                raw = body.get('data') or ''
                m = re.match(r'^data:(image/[a-z+]+);base64,(.+)$', raw, re.S)
                if not m:
                    self._json({'ok': False, 'error': '照片格式不对，请换一张'}, 400)
                    return
                mime, b64 = m.group(1), m.group(2)
                ext = {'image/png': '.png', 'image/jpeg': '.jpg', 'image/jpg': '.jpg',
                       'image/gif': '.gif', 'image/webp': '.webp'}.get(mime)
                if not ext:
                    self._json({'ok': False, 'error': '只支持 PNG、JPG、GIF、WEBP'}, 400)
                    return
                try:
                    blob = base64.b64decode(b64)
                except Exception:
                    self._json({'ok': False, 'error': '照片数据损坏'}, 400)
                    return
                if len(blob) > 6 * 1024 * 1024:
                    self._json({'ok': False, 'error': '照片太大了，请用 6MB 以内的'}, 400)
                    return
                # 清掉旧照片
                d0 = load_data()
                old = (d0.get('pet') or {}).get('photo') or ''
                if old:
                    try:
                        ofp = os.path.join(PET_DIR, os.path.basename(old))
                        if os.path.isfile(ofp):
                            os.remove(ofp)
                    except OSError:
                        pass
                fn = 'pet_%s%s' % (datetime.datetime.now().strftime('%Y%m%d%H%M%S%f'), ext)
                with open(os.path.join(PET_DIR, fn), 'wb') as fh:
                    fh.write(blob)
                d = load_data()
                pst = pet_state(d)
                pst['photo'] = fn
                d['pet'] = pst
                save_data(d)
                self._json({'ok': True, 'pet': pst})
                return

            if p == '/api/pet/photo/del':
                d = load_data()
                pst = pet_state(d)
                old = pst.get('photo') or ''
                if old:
                    try:
                        ofp = os.path.join(PET_DIR, os.path.basename(old))
                        if os.path.isfile(ofp):
                            os.remove(ofp)
                    except OSError:
                        pass
                pst['photo'] = ''
                d['pet'] = pst
                save_data(d)
                self._json({'ok': True, 'pet': pst})
                return

            if p == '/api/quit':
                self._json({'ok': True})
                threading.Thread(target=self.server.shutdown, daemon=True).start()
                return

        except ValueError as e:
            self._json({'ok': False, 'error': str(e)}, 400)
            return
        except Exception as e:
            self._json({'ok': False, 'error': '出错了：%s' % e}, 500)
            return

        self._json({'ok': False, 'error': '没有这个接口'}, 404)


def find_port(start=8765):
    for p in range(start, start + 60):
        s = socket.socket()
        try:
            s.bind(('127.0.0.1', p))
            return p
        except OSError:
            continue
        finally:
            s.close()
    return 0


def main():
    port = 0
    for i, a in enumerate(sys.argv):
        if a in ('-p', '--port') and i + 1 < len(sys.argv):
            try:
                port = int(sys.argv[i + 1])
            except ValueError:
                port = 0
    if not port:
        port = find_port()
    if not port:
        print('找不到可用端口，启动失败。')
        return 1

    httpd = ThreadingHTTPServer(('127.0.0.1', port), Handler)
    url = 'http://127.0.0.1:%d/' % port
    print('C 练习本已启动：%s' % url)
    print('练习目录：%s' % ROOT)
    print('关掉这个窗口或者点网页上的“退出”就能结束。')
    threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    print('已退出。')
    return 0


if __name__ == '__main__':
    sys.exit(main())