#!/usr/bin/env python3
"""按 analysis/ 中的映射从已存档的原件生成或重验 v2 数值表。默认只预览。"""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import itertools
import json
import math
import re
import sys
import zipfile
from pathlib import Path

import check_package as package

DIMENSIONS = package.NUMERIC_FIELDS
FIELDS = ('record_id entity metric value value_type unit period geography scope value_origin '
          'status source_id source_locator original_value input_ids method missing_reason').split()
FORMATS = {
    'csv': {'encoding', 'delimiter', 'header_row', 'end_row'},
    'xlsx': {'sheet', 'header_row', 'end_row'},
    'json': {'encoding', 'rows', 'check', 'paging'},
}


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def unique_object(pairs):
    obj = dict(pairs)
    require(len(obj) == len(pairs), 'JSON 有重复字段')
    return obj


def load_spec(path):
    spec = json.loads(package.read(path), object_pairs_hook=unique_object)
    require(isinstance(spec, dict) and spec.get('format') in FORMATS, 'format 须为 csv / json / xlsx')
    common = {'format', 'sources', 'columns', 'fixed', 'period_columns', 'where',
              'expected', 'missing', 'value_origin', 'thousands'}
    unknown = spec.keys() - common - FORMATS[spec['format']]
    require(not unknown, f'未知映射项 {sorted(unknown)}')
    sources = spec.get('sources')
    require(isinstance(sources, list) and sources and all(isinstance(s, str) and package.ID_RE.fullmatch(s)
            for s in sources) and len(sources) == len(set(sources)), 'sources 须为不重复的来源 ID 数组')
    require(spec.get('value_origin') in ('reported', 'estimate'), '请声明 reported 或 estimate')
    for key in ('fixed', 'columns', 'period_columns', 'where', 'missing', 'check', 'paging'):
        mapping = spec.setdefault(key, {})
        require(isinstance(mapping, dict) and all(isinstance(v, str) and v.strip() for v in mapping.values()),
                f'{key} 需要非空字符串作为映射值')
    fixed, columns = spec['fixed'], spec['columns']
    wide = bool(spec['period_columns'])
    required = set(DIMENSIONS) - {'period'} if wide else set(DIMENSIONS) | {'value'}
    require(not fixed.keys() & columns.keys() and fixed.keys() | columns.keys() == required
            and 'value' not in fixed, 'fixed 和 columns 应互补覆盖六维及 value，宽表另用 period_columns 指定期间与值')
    require(len(set(spec['period_columns'].values())) == len(spec['period_columns']), '同一列不能代表多个期间')
    require(all(k and k == k.strip() for k in spec['period_columns']), '宽表期间不能为空或含首尾空格')
    value_columns = set(spec['period_columns'].values()) if wide else {columns['value']}
    require(value_columns.isdisjoint(v for k, v in columns.items() if k != 'value'),
            '数值列和维度列不能使用同一字段')
    require(spec.get('thousands') in (None, ','), 'thousands 仅支持显式指定英文逗号')
    if spec['format'] == 'xlsx':
        require(spec.get('sheet'), '请指定工作表 sheet')
    if spec['paging']:
        require({'page', 'pages', 'total'} <= spec['paging'].keys() <= {'page', 'pages', 'total', 'revision'},
                'paging 需 page/pages/total，可选 revision')
    expected = spec.get('expected', {})
    require(isinstance(expected, dict) and 'period' in expected and expected.keys() <= set(DIMENSIONS),
            'expected 至少需列出预期期间 period')
    for key, values in expected.items():
        require(isinstance(values, list) and values and all(isinstance(v, str) and v.strip() == v and v
                for v in values) and len(set(values)) == len(values), f'expected.{key} 需要不重复的非空字符串数组')
    return spec


def original(pkg, sid):
    files = list((pkg / 'raw/sources').glob(sid + '-*.md'))
    require(len(files) == 1, f'{sid} 需唯一快照')
    meta, _ = package.parse_yaml_header(package.read(files[0]))
    names = meta.get('original_files')
    require(meta.get('id') == sid and isinstance(names, list) and names, f'{sid} 找不到对应原件')
    path = pkg / names[0]
    require(path.parent in (pkg / 'raw/files', pkg / 'raw/user-provided') and path.is_file(),
            f'{sid} 原件路径无效')
    require(package.sha256_of(path) == meta.get('sha256'), f'{sid} 原件哈希不一致')
    return path


def pointer(obj, path):
    # 逐级寻址，不执行表达式。根数组用空字符串。
    require(isinstance(path, str) and (path == '' or path.startswith('/')), f'需要 JSON Pointer {path!r}')
    for part in path.split('/')[1:]:
        part = part.replace('~1', '/').replace('~0', '~')
        if isinstance(obj, dict) and part in obj:
            obj = obj[part]
        elif isinstance(obj, list) and re.fullmatch(r'0|[1-9][0-9]*', part) and int(part) < len(obj):
            obj = obj[int(part)]
        else:
            raise ValueError(f'缺少 JSON 路径 {path}')
    return obj


def decoded(path, spec):
    text = path.read_bytes().decode(spec.get('encoding', 'utf-8-sig')).removeprefix('\ufeff')
    require('\ufffd' not in text and '\x00' not in text and not text.lstrip().startswith('<'), '请核对编码或错误页面')
    return text


def json_rows(path, spec, pages):
    # 数字保留 API 的原始精度和指数写法。
    def invalid(token):
        raise ValueError('非法 JSON 数值 ' + token)
    doc = json.loads(decoded(path, spec), parse_float=str, parse_int=str, parse_constant=invalid,
                     object_pairs_hook=unique_object)
    for key, value in spec['check'].items():
        require(pointer(doc, key) == value, f'响应状态或元数据不符 {key}')
    base = spec.get('rows', '')
    rows = pointer(doc, base)
    require(isinstance(rows, list) and rows, f'{base} 未取得非空记录数组')
    selected = selectors(spec)
    if spec['paging']:
        info = {key: pointer(doc, ref) for key, ref in spec['paging'].items()}
        for key in ('page', 'pages', 'total'):
            require(isinstance(info[key], str) and info[key].isdigit(), f'分页字段 {key} 不是整数')
        if 'revision' in info:
            require(isinstance(info['revision'], str) and info['revision'].strip(), '缺少分页版本')
        pages.append((int(info['page']), int(info['pages']), int(info['total']), info.get('revision')))
    for index, row in enumerate(rows):
        require(isinstance(row, (dict, list)), f'{base}/{index} 不是记录')
        yield index, {key: (pointer(row, key), f'{base}/{index}{key}') for key in selected}


def selectors(spec):
    return set(spec['columns'].values()) | set(spec['period_columns'].values()) | set(spec['where'])


def tabular_rows(lines, spec):
    start, end = spec.get('header_row', 1), spec.get('end_row')
    require(type(start) is int and start > 0 and (end is None or type(end) is int and end > start),
            'header_row/end_row 需为正整数，末行须在表头之后')
    is_excel = spec['format'] == 'xlsx'
    selected = selectors(spec)
    positions = {}
    for index, row in enumerate(lines, 1):
        if index < start:
            continue
        if end and index > end:
            break
        if index == start:
            header = [str(c.value if c.value is not None else '').strip() if is_excel else c.strip() for c in row]
            for name in selected:
                require(header.count(name) == 1, f'第 {index} 行缺少列或列名重复 {name!r}')
                positions[name] = header.index(name)
            continue
        if not any((c.value is not None if is_excel else c.strip()) for c in row):
            continue
        require(is_excel or len(row) == len(header), f'CSV 第 {index} 条与表头列数不同')
        result = {}
        for name, offset in positions.items():
            if is_excel:
                from openpyxl.utils import get_column_letter
                loc = f"{spec['sheet']}!{get_column_letter(offset + 1)}{index}"
                cell = row[offset] if offset < len(row) else None
                require(cell is None or cell.data_type not in ('f', 'e'), f'{loc} 为公式或错误单元格，需另行核验')
                value = cell.value if cell is not None else None
                if cell and isinstance(value, (float, int)) and '%' in cell.number_format:
                    raise ValueError(f'{loc} 使用百分比显示格式，请核对存储值与显示单位后单独处理')
            else:
                loc = f'CSV 记录 {index} / 列 {offset + 1} ({name})'
                value = row[offset]
            result[name] = value, loc
        yield index, result


def table_rows(path, spec, pages):
    if spec['format'] == 'json':
        yield from json_rows(path, spec, pages)
    elif spec['format'] == 'csv':
        stream = io.StringIO(decoded(path, spec), newline='')
        yield from tabular_rows(csv.reader(stream, delimiter=spec.get('delimiter', ','), strict=True), spec)
    else:
        try:
            import openpyxl
        except ImportError:
            raise ValueError('读取 XLSX 需在已有 openpyxl 的环境运行，或核对原表后人工提取') from None
        with zipfile.ZipFile(path) as archive:
            require(sum(i.file_size for i in archive.infolist()) <= 256 * 1024 * 1024, '解压后工作簿过大，请分表处理')
        with path.open('rb') as source:
            book = openpyxl.load_workbook(source, read_only=True, data_only=False, keep_links=False)
            try:
                require(spec['sheet'] in book.sheetnames, f"工作表不存在 {spec['sheet']}")
                sheet = book[spec['sheet']]
                # 部分导出器声明的使用区域过小，按实际数据读取。
                sheet.reset_dimensions()
                yield from tabular_rows(sheet.iter_rows(), spec)
            finally:
                book.close()


def scalar(value, loc):
    require(not isinstance(value, (dict, list, bool)), f'{loc} 需要标量文本或数字')
    return '' if value is None else str(value).strip()


def number(value, unit, loc, spec):
    text = scalar(value, loc)
    if not text:
        return '', '原件为 null' if value is None and spec['format'] == 'json' else '原件为空'
    if text in spec['missing']:
        return '', spec['missing'][text]
    if unit == '%' and text.endswith('%'):
        text = text[:-1].strip()
    if spec.get('thousands') and re.fullmatch(r'[+-]?[0-9]{1,3}(?:,[0-9]{3})+(?:\.[0-9]+)?', text):
        text = text.replace(',', '')
    require(re.fullmatch(r'[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?', text)
            and package.finite_number(text), f'{loc} 无法无歧义提取数值 {text[:80]!r}，请检查单位、缺失符、分隔符')
    return text, ''


def observations(row, spec, sid, dataset, index):
    if any(scalar(*row[k]) != v for k, v in spec['where'].items()):
        return
    dims = dict(spec['fixed'])
    for field, key in spec['columns'].items():
        if field != 'value':
            dims[field] = scalar(*row[key])
            require(dims[field], f'{row[key][1]} 维度 {field} 为空')
    wide = spec['period_columns']
    for period, key in (wide or {dims['period']: spec['columns']['value']}).items():
        dims['period'] = period
        raw, loc = row[key]
        value, reason = number(raw, dims['unit'], loc, spec)
        # 以原列定位，扩展年份或重排映射时已引用的记录不改号。
        suffix = '-' + hashlib.sha256(key.encode()).hexdigest()[:16] if wide else ''
        yield dict(dims, record_id=f'{sid}-{dataset}-{index}{suffix}', value=value, value_type='number',
                   value_origin=spec['value_origin'], status='missing' if reason else 'present',
                   source_id=sid, source_locator=loc, original_value='' if raw is None else str(raw),
                   input_ids='', method='', missing_reason=reason)


def extract(pkg, spec, dataset):
    pages, records = [], {}
    scanned = 0
    for sid in spec['sources']:
        for index, row in table_rows(original(pkg, sid), spec, pages):
            scanned += 1
            for obs in observations(row, spec, sid, dataset, index):
                key = tuple(obs[k] for k in DIMENSIONS)
                require(key not in records, f'{sid} {obs["source_locator"]} 业务键重复 {key}，请检查分页、维度或修订')
                records[key] = obs
    if pages:
        require(len({p[1:4] for p in pages}) == 1, '各页总量、页数或版本不一致')
        require(pages[0][1] == len(pages) and sorted(p[0] for p in pages) == list(range(1, len(pages)+1)),
                '分页不连续、重复或不完整')
        require(scanned == pages[0][2], '取得的原始记录数与分页 total 不一致')
    require(records, '没有匹配记录，请核对来源、筛选、表头和页码')
    expected = spec['expected']
    keys = list(expected)
    counts = {k: set() for k in keys}
    for row in records.values():
        for k in keys:
            counts[k].add(row[k])
    for k in keys:
        extra = counts[k] - set(expected[k])
        require(not extra, f'实际 {k} 超出预期范围 {sorted(extra)[:8]}，请核对筛选')
    other = [d for d in DIMENSIONS if d not in keys]
    groups = {tuple(row[k] for k in other) for row in records.values()}
    total = len(groups) * math.prod(len(values) for values in expected.values())
    absent = total - len(records)
    examples = []
    if absent:
        for group in sorted(groups):
            for combo in itertools.product(*expected.values()):
                dims = dict(zip(other + keys, group + combo))
                if tuple(dims[k] for k in DIMENSIONS) not in records:
                    examples.append(dims)
                    if len(examples) >= 10:
                        break
            if len(examples) >= 10:
                break
    missing = [r['record_id'] for r in records.values() if r['status'] == 'missing']
    require(len(missing) < len(records), '记录全部缺值，请复查响应并记录缺口')
    stats = dict(scanned=scanned, expected=total, present=len(records)-len(missing), missing=len(missing),
                 absent=absent, absent_examples=examples, missing_examples=missing[:10])
    return list(records.values()), stats


def run(pkg, dataset, write=False, verify=False):
    pkg = Path(pkg).expanduser().resolve()
    require(re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]*', dataset), '数据集名称只用英文字母、数字、连字符、下划线')
    require(not any(p.is_symlink() for p in pkg.rglob('*')), '研究包不接受符号链接')
    config = json.loads(package.read(pkg / 'package.json'))
    require(config.get('schema_version') == 2 and config.get('data_status') == 'available', '需要声明有数据的 v2 研究包')
    if write:
        require(not (pkg / 'manifest-sha256.txt').exists(), '已封包，禁止写入')
    spec = load_spec(pkg / 'analysis' / (dataset + '.json'))
    rows, counts = extract(pkg, spec, dataset)
    target = pkg / 'data/extracted' / (dataset + '.csv')
    if verify:
        with target.open(encoding='utf-8-sig', newline='') as f:
            reader = csv.DictReader(f, strict=True)
            require(reader.fieldnames == FIELDS, '重验表头与提取格式不符')
            saved = list(reader)
        require(len(saved) == len(rows) and {r['record_id']: r for r in saved} == {r['record_id']: r for r in rows},
                '重验失败，提取表与原件及映射不一致')
    elif write:
        out = io.StringIO(newline='')
        writer = csv.DictWriter(out, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open('x', encoding='utf-8', newline='') as f:
            f.write(out.getvalue())
    return dict(mode='verify' if verify else 'write' if write else 'preview',
                path=target.relative_to(pkg).as_posix(), coverage='partial' if counts['missing'] or counts['absent']
                else 'complete', **counts, sample=rows[:2])


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('package', help='研究包根目录')
    parser.add_argument('dataset', help='映射 analysis/<dataset>.json，输出 data/extracted/<dataset>.csv')
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--write', action='store_true', help='仅新建提取表，不覆盖已有文件')
    mode.add_argument('--verify', action='store_true', help='只读重算并逐条核对已有提取表')
    args = parser.parse_args(argv)
    try:
        result = run(args.package, args.dataset, args.write, args.verify)
    except (OSError, ValueError, TypeError, AttributeError, LookupError, csv.Error, zipfile.BadZipFile) as exc:
        print(json.dumps({'ok': False, 'error': str(exc)}, ensure_ascii=False))
        return 1
    print(json.dumps({'ok': True, **result}, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    sys.exit(main())
