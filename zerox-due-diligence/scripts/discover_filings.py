"""从公司名称或 CIK 定位 SEC 披露原件。默认离线，结果仅含发现线索。"""
import argparse
import json
import os
import re
import time
from pathlib import Path
from urllib.parse import quote
from urllib.request import Request, urlopen

from common import InputError, cli, emit, iso_date, load_json

TICKERS = "https://www.sec.gov/files/company_tickers.json"
SUBMISSIONS = "https://data.sec.gov/submissions/"
ARCHIVES = "https://www.sec.gov/Archives/edgar/data/"
ACCESSION = re.compile(r"[0-9]{10}-[0-9]{2}-[0-9]{6}")
MAX_BYTES = 32 * 1024 * 1024


def cik_number(value):
    if not re.fullmatch(r"[0-9]{1,10}", str(value)) or int(value) == 0:
        raise InputError("CIK 须为 1–10 位正整数")
    return str(value).zfill(10)


def normalized(value):
    return " ".join(re.findall(r"[^\W_]+", value.casefold()))


def search_routes(name):
    # 带入用户给定的原名，搜索式交给可用的网页搜索工具执行。
    subject = '"' + name.replace('"', ' ').strip() + '"'
    return [
        {"scope": "identity", "query": f"{subject} (注册号 OR 公司全称 OR company number OR legal name)"},
        {"scope": "US", "query": f"site:sec.gov/Archives/edgar/data {subject}"},
        {"scope": "UK", "query": f"site:find-and-update.company-information.service.gov.uk/company {subject}"},
        {"scope": "HK", "query": f"site:hkexnews.hk {subject} (年報 OR annual report)"},
        {"scope": "CN", "query": f"site:cninfo.com.cn {subject} (年度报告 OR 招股说明书)"},
    ]


class Reader:
    def __init__(self, snapshot, user_agent):
        self.snapshot = snapshot
        self.user_agent = user_agent
        self.previous = 0.0

    def read(self, url):
        if self.snapshot is not None:
            return load_json(self.snapshot / url.rsplit("/", 1)[1])
        # 顺序请求，每个进程每秒最多 4 次。HTTP 错误直接交给上层记录。
        time.sleep(max(0, 0.25 - (time.monotonic() - self.previous)))
        self.previous = time.monotonic()
        req = Request(url, headers={"User-Agent": self.user_agent, "Accept": "application/json"})
        try:
            with urlopen(req, timeout=25) as response:
                content = response.read(MAX_BYTES + 1)
            if len(content) > MAX_BYTES:
                raise InputError("索引超过单文件读取上限")
            return json.loads(content)
        except (ValueError, OSError) as exc:
            raise InputError(f"读取 {url} 失败：{exc}") from exc


def resolve_name(index, query):
    if not isinstance(index, dict):
        raise InputError("公司名称索引格式错误")
    scan = {}
    key = normalized(query)
    for row in index.values():
        if not isinstance(row, dict):
            raise InputError("公司索引条目格式错误")
        name, ticker = row.get("title"), row.get("ticker")
        if not isinstance(name, str) or not isinstance(ticker, str):
            raise InputError("公司索引缺少名称或证券代码")
        legal = normalized(name)
        exact = key == legal or query.strip().casefold() == ticker.casefold()
        if not exact and key not in legal:
            continue
        cik = cik_number(row.get("cik_str"))
        candidate = scan.setdefault(cik, {"cik": cik, "title": name, "tickers": [], "exact": False})
        candidate["tickers"].append(ticker)
        candidate["exact"] |= exact
    candidates = sorted(scan.values(), key=lambda item: (not item["exact"], item["title"], item["cik"]))
    exact = [item for item in candidates if item["exact"]]
    return (exact[0]["cik"] if len(exact) == 1 else None), candidates


def extract_rows(page, cik, source_url, since, as_of, forms):
    required = ("accessionNumber", "form", "filingDate", "primaryDocument")
    if not isinstance(page, dict) or any(not isinstance(page.get(key), list) for key in required):
        raise InputError("披露索引缺少必需列")
    columns = [page[key] for key in required]
    if len({len(column) for column in columns}) != 1:
        raise InputError("披露索引列长度不一致")
    rows = []
    for accession, form, filed, doc in zip(*columns):
        iso_date(filed)
        if not isinstance(form, str) or not form:
            raise InputError("披露索引申报类型缺失")
        if filed > as_of or (since and filed < since) or (forms and form not in forms):
            continue
        if not isinstance(accession, str) or not ACCESSION.fullmatch(accession):
            raise InputError("披露流水号格式错误")
        folder = f"{ARCHIVES}{int(cik)}/{accession.replace('-', '')}/"
        if not isinstance(doc, str) or (doc and any(
                part in ("", ".", "..") or not re.fullmatch(r"[A-Za-z0-9_.-]+", part)
                for part in doc.split("/"))):
            raise InputError("披露文件名格式错误")
        rows.append({"accession": accession, "form": form, "amendment": form.endswith("/A"),
                     "filed": filed, "index_url": f"{folder}{accession}-index.htm",
                     "document_url": folder + quote(doc) if doc else None,
                     "source_index": source_url, "reading_status": "metadata_only"})
    return rows


def discover(args, reader):
    query = args.name.strip() if args.name else cik_number(args.cik)
    if args.name and not normalized(query):
        raise InputError("名称须包含可检索的文字")
    iso_date(args.as_of)
    if args.since and iso_date(args.since) > iso_date(args.as_of):
        raise InputError("起始日不能晚于截止日")
    if args.limit < 1:
        raise InputError("显示条数必须大于零")
    forms = {value.strip().upper() for value in args.forms.split(",") if value.strip()} if args.forms else set()
    result = {"status": "plan_only", "mode": "snapshot" if args.snapshot else "online" if args.online else "plan",
              "query": query, "as_of": args.as_of, "since": args.since, "forms": sorted(forms),
              "sec_lookup": TICKERS if args.name else SUBMISSIONS + f"CIK{query}.json",
              "routes": search_routes(query), "candidates": [], "filings": [], "issues": []}
    if not args.snapshot and not args.online:
        return result
    cik = None if args.name else query
    if args.name:
        try:
            cik, candidates = resolve_name(reader.read(TICKERS), query)
        except InputError as exc:
            result.update(status="index_unavailable", issues=[{"url": TICKERS, "reason": str(exc)}])
            return result
        result.update(candidate_count=len(candidates), candidates=candidates[:20])
        if not cik:
            result["status"] = "identity_unresolved"
            return result
    root_url = SUBMISSIONS + f"CIK{cik}.json"
    result.update(cik=cik, submissions_url=root_url)
    try:
        root = reader.read(root_url)
        if not isinstance(root, dict) or cik_number(root.get("cik")) != cik:
            raise InputError("CIK 与返回的申报主体不一致")
        filings = root.get("filings")
        if not isinstance(filings, dict) or not isinstance(filings.get("files"), list):
            raise InputError("缺少 filings.files 历史目录")
    except InputError as exc:
        result.update(status="index_unavailable", issues=[{"url": root_url, "reason": str(exc)}])
        return result
    result["current_sec_name"] = root.get("name")
    by_accession = {}
    pages = [root_url]

    def collect(page, source):
        for row in extract_rows(page, cik, source, args.since, args.as_of, forms):
            by_accession.setdefault(row["accession"], row)

    try:
        collect(filings.get("recent"), root_url)
    except InputError as exc:
        result["issues"].append({"url": root_url, "reason": str(exc)})
    for file in filings["files"]:
        url = root_url
        try:
            if not isinstance(file, dict) or not isinstance(file.get("name"), str) or not re.fullmatch(
                    rf"CIK{cik}-submissions-[0-9]+\.json", file["name"]):
                raise InputError("历史分片文件名异常")
            url = SUBMISSIONS + file["name"]
            first, last = iso_date(file.get("filingFrom")), iso_date(file.get("filingTo"))
            if first > last:
                raise InputError("历史分片日期顺序异常")
            if first.isoformat() > args.as_of or (args.since and last.isoformat() < args.since):
                continue
            pages.append(url)
            collect(reader.read(url), url)
        except InputError as exc:
            result["issues"].append({"url": url, "reason": str(exc)})
    ordered = sorted(by_accession.values(), key=lambda row: (row["filed"], row["accession"]), reverse=True)
    result.update(status="partial" if result["issues"] else "index_searched", pages_attempted=pages,
                  matched_count=len(ordered), truncated=len(ordered) > args.limit, filings=ordered[:args.limit])
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subject = parser.add_mutually_exclusive_group(required=True)
    subject.add_argument("--name", help="当前 SEC 名称或证券代码，也可用原名生成跨市场路线")
    subject.add_argument("--cik", help="SEC 注册主体 CIK")
    parser.add_argument("--as-of", required=True, help="截至此申报日，含当日")
    parser.add_argument("--since", help="自此申报日起，含当日")
    parser.add_argument("--forms", help="逗号分隔的精确表单类型，修订件须单列，如 10-K,10-K/A")
    parser.add_argument("--limit", type=int, default=15)
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--snapshot", type=Path, help="含 SEC 官方原样 JSON 的目录")
    source.add_argument("--online", action="store_true", help="从 SEC 公共端点读取索引")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    user_agent = os.environ.get("SEC_USER_AGENT", "").strip()
    if args.online and not user_agent:
        raise InputError("联网需设置 SEC_USER_AGENT，标明实际机构与公开联系方式（SEC 示例使用邮箱）")
    result = discover(args, Reader(args.snapshot, user_agent))
    emit(result, args.output)
    return 2 if result["status"] in ("index_unavailable", "partial") else 0


if __name__ == "__main__":
    raise SystemExit(cli(main))
