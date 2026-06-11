# -*- coding: utf-8 -*-
"""
Hydrogen News Dashboard v5 Draft
- Google News RSS 기반 수동 수집형 Streamlit 대시보드
- 기본 페이지: 이슈 데이터
- 보조 페이지: 뉴스목록
- 자동 수집 없음 / 버튼 수집만 수행
"""

from __future__ import annotations

import csv
import hashlib
import html
import math
import os
import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, Iterable, List, Tuple
from urllib.parse import quote_plus

import pandas as pd
import streamlit as st

try:
    import feedparser
except Exception:  # pragma: no cover
    feedparser = None

try:
    from bs4 import BeautifulSoup
except Exception:  # pragma: no cover
    BeautifulSoup = None

try:
    from zoneinfo import ZoneInfo
except Exception:  # pragma: no cover
    ZoneInfo = None


APP_VERSION = "v5_fix11_streamlit_cloud_ready"
BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
LOG_DIR = BASE_DIR / "logs"
NEWS_CSV = DATA_DIR / "news_cache.csv"
COLLECT_LOG_CSV = LOG_DIR / "collection_logs.csv"
DATA_DIR.mkdir(exist_ok=True)
LOG_DIR.mkdir(exist_ok=True)

KST = ZoneInfo("Asia/Seoul") if ZoneInfo else timezone(timedelta(hours=9))
HANWHA_ORANGE = "#F37321"
HANWHA_ORANGE_DARK = "#E85E00"
HANWHA_ORANGE_LIGHT = "#F89B6C"
HANWHA_ORANGE_PALE = "#FFF3EA"
TEXT_DARK = "#222222"
TEXT_MID = "#6B7280"
BORDER = "#E9E9E9"
CARD_BG = "#FFFFFF"
BG = "#F7F7F8"

FIELD_ORDER = [
    "암모니아·수소",
    "청정수소 입찰시장",
    "청정수소",
    "수소발전",
    "전력계통",
    "계통 포화",
    "암모니아 크래킹",
]

FIELD_CONFIG: Dict[str, Dict[str, object]] = {
    "암모니아·수소": {
        "icon": "●",
        "desc": "암모니아 기반 수소 운송·혼소·공급망 이슈",
        "queries": ["암모니아 수소", "암모니아 혼소", "수소 암모니아 공급망"],
    },
    "청정수소 입찰시장": {
        "icon": "⚖",
        "desc": "CHPS·입찰·계약·제도 관련 이슈",
        "queries": ["청정수소 입찰", "CHPS 수소 입찰", "수소발전 입찰"],
    },
    "청정수소": {
        "icon": "◆",
        "desc": "청정수소 인증·생산·정책·사업화 이슈",
        "queries": ["청정수소", "그린수소", "블루수소"],
    },
    "수소발전": {
        "icon": "⚡",
        "desc": "수소·암모니아 발전 및 전력시장 연계 이슈",
        "queries": ["수소발전", "수소 혼소 발전", "연료전지 발전"],
    },
    "전력계통": {
        "icon": "▵",
        "desc": "송전망·접속·계통 안정성 이슈",
        "queries": ["전력계통 수소", "송전망 계통", "계통연계 수소"],
    },
    "계통 포화": {
        "icon": "◴",
        "desc": "재생에너지 접속 지연·계통 병목 이슈",
        "queries": ["계통 포화", "전력망 포화", "재생에너지 접속 대기"],
    },
    "암모니아 크래킹": {
        "icon": "▲",
        "desc": "암모니아 분해·수소 추출 기술 이슈",
        "queries": ["암모니아 크래킹", "암모니아 분해 수소", "암모니아 수소 추출"],
    },
}

BASE_KEYWORDS = [
    "수소", "암모니아", "청정수소", "수소발전", "수전해", "연료전지", "그린수소", "블루수소",
    "수소경제", "계통", "송전망", "CHPS", "입찰", "크래킹", "혼소",
]

IMPORTANCE_KEYWORDS_HIGH = [
    "입찰", "가이드라인", "계통 포화", "전력망", "보조금", "규제", "계약", "공급망", "크래킹", "실증", "허브",
]
IMPORTANCE_KEYWORDS_MED = ["정책", "투자", "확대", "지원", "계획", "협력", "사업", "생산", "인프라", "수출"]


@dataclass
class CollectResult:
    status: str
    collected_count: int
    inserted_count: int
    duplicate_count: int
    error_message: str = ""


def now_kst() -> datetime:
    return datetime.now(tz=KST)


def today_kst() -> date:
    return now_kst().date()


def strip_html(text: str) -> str:
    if not text:
        return ""
    if BeautifulSoup:
        text = BeautifulSoup(text, "html.parser").get_text(" ")
    text = re.sub(r"<[^>]+>", " ", str(text))
    text = html.unescape(text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def safe_text(text: object, max_len: int | None = None) -> str:
    value = "" if text is None else str(text)
    value = strip_html(value)
    if max_len and len(value) > max_len:
        return value[: max_len - 1].rstrip() + "…"
    return value




def compact_html(markup: str) -> str:
    """Streamlit markdown이 들여쓰기 HTML을 코드블록으로 오인하지 않도록 정리한다."""
    lines = []
    for line in str(markup).splitlines():
        stripped = line.strip()
        if stripped:
            lines.append(stripped)
    return "\n".join(lines)


def render_html(markup: str) -> None:
    st.markdown(compact_html(markup), unsafe_allow_html=True)

def parse_google_title(title: str) -> Tuple[str, str]:
    title = strip_html(title)
    if " - " in title:
        parts = title.rsplit(" - ", 1)
        return parts[0].strip(), parts[1].strip()
    return title, "Google News"


def make_hash(title: str, link: str) -> str:
    raw = f"{strip_html(title).lower()}|{str(link).strip().lower()}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


def classify_importance(title: str, summary: str, field: str) -> str:
    text = f"{title} {summary} {field}"
    high_hit = sum(1 for kw in IMPORTANCE_KEYWORDS_HIGH if kw in text)
    med_hit = sum(1 for kw in IMPORTANCE_KEYWORDS_MED if kw in text)
    if high_hit >= 2 or (field in ["청정수소 입찰시장", "계통 포화", "암모니아 크래킹"] and high_hit >= 1):
        return "높음"
    if high_hit >= 1 or med_hit >= 2:
        return "중간"
    return "낮음"


def extract_keywords(title: str, summary: str) -> List[str]:
    text = f"{title} {summary}"
    found = []
    for kw in BASE_KEYWORDS:
        if kw.lower() in text.lower() and kw not in found:
            found.append(kw)
    if not found:
        # 한글 명사성 토큰 간단 추출
        tokens = re.findall(r"[가-힣A-Za-z0-9]{2,}", text)
        for token in tokens[:4]:
            if token not in found:
                found.append(token)
    return found[:5]


def format_dt(value: object) -> str:
    if pd.isna(value) or value == "":
        return "-"
    try:
        dt = pd.to_datetime(value)
        if dt.tzinfo is None:
            dt = dt.tz_localize(KST)
        else:
            dt = dt.tz_convert(KST)
        return dt.strftime("%Y-%m-%d %H:%M")
    except Exception:
        return str(value)[:16]


def format_date(value: object) -> str:
    try:
        dt = pd.to_datetime(value)
        return dt.strftime("%Y-%m-%d")
    except Exception:
        return "-"


def empty_news_dataframe() -> pd.DataFrame:
    """실제 RSS 수집 데이터가 없을 때 사용하는 빈 데이터프레임. 샘플 기사는 생성하지 않는다."""
    return pd.DataFrame(
        columns=[
            "title", "summary", "source", "published_at", "field", "keyword",
            "importance", "link", "collected_at", "hash_key", "is_sample",
        ]
    )


def ensure_columns(df: pd.DataFrame) -> pd.DataFrame:
    required = ["title", "summary", "source", "published_at", "field", "keyword", "importance", "link", "collected_at", "hash_key", "is_sample"]
    for col in required:
        if col not in df.columns:
            df[col] = False if col == "is_sample" else ""
    return df[required]


@st.cache_data(show_spinner=False)
def load_news_data_cached(path_str: str, mtime: float | None) -> pd.DataFrame:
    path = Path(path_str)
    if path.exists():
        try:
            df = pd.read_csv(path, encoding="utf-8-sig")
            df = ensure_columns(df)
            if len(df) > 0:
                return df
        except Exception:
            pass
    return empty_news_dataframe()


def load_news_data() -> pd.DataFrame:
    mtime = NEWS_CSV.stat().st_mtime if NEWS_CSV.exists() else None
    df = load_news_data_cached(str(NEWS_CSV), mtime).copy()
    df["published_at_dt"] = pd.to_datetime(df["published_at"], errors="coerce")
    # timezone 보정
    if not df.empty:
        try:
            if df["published_at_dt"].dt.tz is None:
                df["published_at_dt"] = df["published_at_dt"].dt.tz_localize(KST)
        except Exception:
            pass
    return df


def append_news_rows(rows: List[Dict[str, object]]) -> CollectResult:
    existing = pd.DataFrame()
    if NEWS_CSV.exists():
        try:
            existing = pd.read_csv(NEWS_CSV, encoding="utf-8-sig")
        except Exception:
            existing = pd.DataFrame()
    existing = ensure_columns(existing) if len(existing.columns) else pd.DataFrame(columns=ensure_columns(pd.DataFrame()).columns)
    existing_hashes = set(existing.get("hash_key", pd.Series(dtype=str)).dropna().astype(str).tolist())

    new_rows = []
    duplicate_count = 0
    for row in rows:
        h = str(row.get("hash_key") or make_hash(str(row.get("title", "")), str(row.get("link", ""))))
        row["hash_key"] = h
        row["is_sample"] = False
        if h in existing_hashes:
            duplicate_count += 1
            continue
        existing_hashes.add(h)
        new_rows.append(row)

    if new_rows:
        incoming = ensure_columns(pd.DataFrame(new_rows))
        out = pd.concat([existing, incoming], ignore_index=True)
        out.to_csv(NEWS_CSV, index=False, encoding="utf-8-sig")
    return CollectResult("성공", len(rows), len(new_rows), duplicate_count)


def write_collect_log(result: CollectResult, started_at: datetime, finished_at: datetime) -> None:
    COLLECT_LOG_CSV.parent.mkdir(exist_ok=True)
    file_exists = COLLECT_LOG_CSV.exists()
    with COLLECT_LOG_CSV.open("a", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=[
                "started_at", "finished_at", "status", "collected_count", "inserted_count", "duplicate_count", "duration_sec", "error_message",
            ],
        )
        if not file_exists:
            writer.writeheader()
        writer.writerow(
            {
                "started_at": started_at.isoformat(),
                "finished_at": finished_at.isoformat(),
                "status": result.status,
                "collected_count": result.collected_count,
                "inserted_count": result.inserted_count,
                "duplicate_count": result.duplicate_count,
                "duration_sec": round((finished_at - started_at).total_seconds(), 2),
                "error_message": result.error_message,
            }
        )


def load_collect_logs() -> pd.DataFrame:
    columns = [
        "started_at", "finished_at", "status", "collected_count",
        "inserted_count", "duplicate_count", "duration_sec", "error_message",
    ]
    if COLLECT_LOG_CSV.exists():
        try:
            df = pd.read_csv(COLLECT_LOG_CSV, encoding="utf-8-sig")
            for col in columns:
                if col not in df.columns:
                    df[col] = ""
            return df[columns]
        except Exception:
            pass
    return pd.DataFrame(columns=columns)


def collect_google_news(selected_fields: List[str], keyword_filters: List[str], start_d: date, end_d: date) -> CollectResult:
    started = now_kst()
    if feedparser is None:
        result = CollectResult("실패", 0, 0, 0, "feedparser 패키지가 설치되지 않았습니다.")
        write_collect_log(result, started, now_kst())
        return result

    rows: List[Dict[str, object]] = []
    fields = selected_fields or FIELD_ORDER
    end_for_query = end_d + timedelta(days=1)

    try:
        for field in fields:
            queries = list(FIELD_CONFIG.get(field, {}).get("queries", []))
            if keyword_filters:
                # 선택 키워드를 각 분야 조건에 추가해 검색 범위를 좁힘
                queries = [f"{q} {' '.join(keyword_filters[:3])}" for q in queries]
            for query in queries:
                q = f"{query} after:{start_d.isoformat()} before:{end_for_query.isoformat()}"
                url = f"https://news.google.com/rss/search?q={quote_plus(q)}&hl=ko&gl=KR&ceid=KR:ko"
                parsed = feedparser.parse(url)
                for entry in parsed.entries[:20]:
                    raw_title = getattr(entry, "title", "")
                    title, source_from_title = parse_google_title(raw_title)
                    source = ""
                    try:
                        source = entry.source.title
                    except Exception:
                        source = source_from_title
                    summary = safe_text(getattr(entry, "summary", ""), 260)
                    link = getattr(entry, "link", "")
                    try:
                        if getattr(entry, "links", None):
                            link = entry.links[0].get("href", link) or link
                    except Exception:
                        pass
                    link = normalize_link(link)
                    if not link:
                        continue
                    published_struct = getattr(entry, "published_parsed", None)
                    if published_struct:
                        # Google RSS published_parsed는 UTC 기준 구조체로 처리
                        dt_utc = datetime(*published_struct[:6], tzinfo=timezone.utc)
                        published_at = dt_utc.astimezone(KST)
                    else:
                        published_at = now_kst()
                    # 기간 2차 필터
                    if not (start_d <= published_at.date() <= end_d):
                        continue
                    keywords = extract_keywords(title, summary)
                    importance = classify_importance(title, summary, field)
                    rows.append(
                        {
                            "title": title,
                            "summary": summary,
                            "source": source,
                            "published_at": published_at.isoformat(),
                            "field": field,
                            "keyword": ", ".join(keywords),
                            "importance": importance,
                            "link": link,
                            "collected_at": now_kst().isoformat(),
                            "hash_key": make_hash(title, link),
                            "is_sample": False,
                        }
                    )
        result = append_news_rows(rows)
        finished = now_kst()
        write_collect_log(result, started, finished)
        load_news_data_cached.clear()
        return result
    except Exception as exc:
        result = CollectResult("실패", len(rows), 0, 0, str(exc))
        write_collect_log(result, started, now_kst())
        return result


def filter_df(df: pd.DataFrame, start_d: date, end_d: date, selected_fields: List[str], selected_keywords: List[str]) -> pd.DataFrame:
    if df.empty:
        return df.copy()
    out = df.copy()
    out["published_at_dt"] = pd.to_datetime(out["published_at"], errors="coerce")
    out = out[out["published_at_dt"].notna()]
    out["published_date"] = out["published_at_dt"].dt.date
    out = out[(out["published_date"] >= start_d) & (out["published_date"] <= end_d)]
    if selected_fields:
        out = out[out["field"].isin(selected_fields)]
    if selected_keywords:
        pattern = "|".join(re.escape(k) for k in selected_keywords if k)
        if pattern:
            out = out[
                out["title"].fillna("").str.contains(pattern, case=False, regex=True)
                | out["summary"].fillna("").str.contains(pattern, case=False, regex=True)
                | out["keyword"].fillna("").str.contains(pattern, case=False, regex=True)
            ]
    out = out.sort_values("published_at_dt", ascending=False)
    return out.reset_index(drop=True)


def inject_css() -> None:
    css = f"""
<style>
:root {{
  --orange: {HANWHA_ORANGE};
  --orange-dark: {HANWHA_ORANGE_DARK};
  --orange-light: {HANWHA_ORANGE_LIGHT};
  --orange-pale: {HANWHA_ORANGE_PALE};
  --bg: {BG};
  --card: {CARD_BG};
  --text: {TEXT_DARK};
  --muted: {TEXT_MID};
  --border: {BORDER};
}}

html, body, [data-testid="stAppViewContainer"] {{ background: var(--bg) !important; color: var(--text); }}
[data-testid="stHeader"] {{ background: rgba(247,247,248,0.72) !important; }}
.block-container {{ padding-top: 1.0rem !important; padding-left: 1.4rem !important; padding-right: 1.4rem !important; max-width: 1450px !important; }}
[data-testid="stSidebar"] {{ background: linear-gradient(180deg, #FFFFFF 0%, #FBFBFC 100%) !important; border-right: 1px solid var(--border); }}
[data-testid="stSidebar"] [data-testid="stMarkdownContainer"] p {{ color: var(--text); }}
[data-testid="stSidebar"] .stButton > button {{
  width: 100%; height: 58px; border-radius: 14px; border: 0; color: white; font-size: 20px; font-weight: 800;
  background: linear-gradient(135deg, var(--orange) 0%, #FF6908 100%); box-shadow: 0 10px 20px rgba(243,115,33,0.22);
}}
[data-testid="stSidebar"] .stButton > button:hover {{ border: 0; color: white; filter: brightness(0.98); transform: translateY(-1px); }}
button[kind="primary"], .stDownloadButton button {{ background: var(--orange) !important; border-color: var(--orange) !important; color:white !important; border-radius: 12px !important; }}
.stTabs [data-baseweb="tab-list"] {{ gap: 28px; border-bottom: 1px solid #ECECEC; background: #fff; padding-left: 22px; border-radius: 16px 16px 0 0; }}
.stTabs [data-baseweb="tab"] {{ height: 64px; padding: 0 8px; font-size: 18px; font-weight: 700; color: #222; }}
.stTabs [aria-selected="true"] {{ color: var(--orange) !important; }}
.stTabs [aria-selected="true"]::after {{ background-color: var(--orange) !important; height: 3px !important; border-radius: 999px; }}
hr {{ margin: 0.8rem 0; }}

.sidebar-brand {{ padding: 10px 2px 8px 2px; }}
.logo-row {{ display:flex; align-items:center; gap:10px; margin-bottom:16px; }}
.logo-mark {{ width:38px; height:38px; border:3px solid var(--orange); border-radius:50%; position:relative; display:inline-block; }}
.logo-mark:before {{ content:""; position:absolute; width:24px; height:24px; border:3px solid var(--orange); border-radius:50%; left:12px; top:5px; opacity:.9; }}
.logo-text {{ font-weight:800; font-size:21px; letter-spacing:.2px; }}
.brand-title {{ font-size:25px; line-height:1.08; font-weight:850; margin: 0; }}
.brand-subtitle {{ color: var(--muted); font-size:14px; margin-top:10px; }}
.side-section-title {{ margin: 20px 0 8px 0; font-weight: 850; font-size:14px; color:#333; display:flex; align-items:center; gap:6px; }}
.side-info {{ background: linear-gradient(180deg, #FFF7EF 0%, #FFF3EA 100%); border:1px solid #F6C7A8; border-radius:14px; padding:15px 14px; font-size:13px; line-height:1.62; color:#5B4334; margin: 18px 0 14px 0; }}
.side-info b {{ color:#D95700; }}
.side-log {{ background:#fff; border:1px solid var(--border); border-radius:14px; padding:14px 14px; margin-top: 16px; box-shadow: 0 8px 20px rgba(0,0,0,.03); }}
.side-log-title {{ font-size:14px; font-weight:850; margin-bottom:10px; display:flex; align-items:center; gap:6px; }}
.log-row {{ display:flex; align-items:center; justify-content:space-between; gap:6px; color:#686E78; font-size:13px; padding:5px 0; }}
.status-ok {{ background:#DDF5E6; color:#258048; padding:3px 8px; border-radius:8px; font-size:12px; font-weight:800; }}
.status-fail {{ background:#FFE6E2; color:#D93025; padding:3px 8px; border-radius:8px; font-size:12px; font-weight:800; }}
.side-footer {{ color:#9AA0A6; font-size:12px; margin-top:30px; padding-top:20px; border-top:1px solid #eee; }}

.app-shell {{ background:#fff; border:1px solid #E7E7E7; border-radius:18px; box-shadow:0 10px 30px rgba(0,0,0,.045); overflow:hidden; margin-bottom:16px; }}
.top-note {{ margin: 0 0 16px 0; display:flex; justify-content:flex-end; }}
.note-pill {{ display:inline-flex; align-items:center; gap:8px; background:#FFF5EC; border:1px solid #F6D2BB; color:#7A4B2A; border-radius:10px; padding:10px 14px; font-size:13px; font-weight:700; }}
.issue-page, .news-page {{ padding: 20px 20px 24px 20px; background:#fff; border:1px solid #ECECEC; border-top:0; border-radius:0 0 18px 18px; box-shadow: 0 12px 28px rgba(0,0,0,.035); }}
.kpi-grid {{ display:grid; grid-template-columns: repeat(4, 1fr); gap:14px; margin-bottom:18px; }}
.kpi-card {{ background:#fff; border:1px solid var(--border); border-radius:16px; padding:20px 22px; display:flex; align-items:center; gap:18px; min-height:112px; box-shadow:0 6px 18px rgba(0,0,0,.025); }}
.kpi-clickable {{ text-decoration:none !important; color:inherit !important; cursor:pointer; transition:transform .12s ease, box-shadow .12s ease, border-color .12s ease; }}
.kpi-clickable:hover {{ transform:translateY(-2px); border-color:var(--orange); box-shadow:0 10px 24px rgba(243,115,33,.16); }}
.kpi-clickable:active {{ transform:translateY(0); }}
.kpi-icon {{ width:58px; height:58px; border-radius:50%; display:flex; align-items:center; justify-content:center; color:#fff; font-weight:900; font-size:26px; background:linear-gradient(135deg, #FF7A00 0%, var(--orange) 100%); box-shadow: inset 0 -4px 10px rgba(0,0,0,.08); }}
.kpi-label {{ font-size:14px; color:#333; font-weight:800; margin-bottom:4px; }}
.kpi-value {{ font-size:28px; font-weight:900; letter-spacing:-.8px; color:#1F2328; }}
.kpi-sub {{ font-size:12px; color:#6B7280; margin-top:2px; }}
.up {{ color:#E53935; font-weight:900; }}
.panel-grid-top {{ display:grid; grid-template-columns: minmax(300px, .95fr) minmax(420px, 1.25fr) minmax(360px, 1.05fr); gap:14px; margin-bottom:14px; align-items:stretch; }}
.panel-grid-bottom {{ display:grid; grid-template-columns: minmax(620px, 1.7fr) minmax(340px, .85fr); gap:14px; align-items:start; }}
.card {{ background:#fff; border:1px solid var(--border); border-radius:16px; box-shadow:0 8px 20px rgba(0,0,0,.025); padding:18px 18px; }}
.card-title-row {{ display:flex; align-items:center; justify-content:space-between; margin-bottom:12px; }}
.card-title {{ font-size:18px; font-weight:850; color:#1F2328; }}
.more {{ color:#6B7280; font-size:12px; border:1px solid #E5E7EB; padding:5px 9px; border-radius:8px; background:#fff; }}
.info-strip {{ display:flex; align-items:center; gap:9px; background:#FFF6EC; border:1px solid #F7D1B9; color:#6B4B38; border-radius:12px; padding:12px 14px; margin-top:16px; font-size:13px; }}
.icon-badge {{ background:var(--orange); color:#fff; display:inline-flex; width:22px; height:22px; border-radius:50%; align-items:center; justify-content:center; font-weight:900; font-size:12px; }}
.legend-row {{ display:flex; align-items:center; gap:8px; margin:9px 0; font-size:14px; color:#444; }}
.dot {{ width:10px; height:10px; border-radius:50%; display:inline-block; }}
.donut-wrap {{ display:flex; align-items:center; justify-content:center; gap:26px; min-height:230px; }}
.donut {{ width:178px; height:178px; border-radius:50%; background: conic-gradient(#FF5945 0 50%, #FFA726 50% 83.3%, #5FCB7B 83.3% 100%); position:relative; }}
.donut:after {{ content:""; position:absolute; inset:38px; background:#fff; border-radius:50%; box-shadow:inset 0 0 0 1px #eee; }}
.donut-center {{ position:absolute; inset:0; display:flex; flex-direction:column; align-items:center; justify-content:center; z-index:2; font-weight:900; color:#222; }}
.donut-center small {{ color:#6B7280; font-size:12px; font-weight:700; }}
.alert-note {{ background:#FFF7ED; border:1px solid #F7D1B9; color:#754B2F; border-radius:10px; padding:10px 12px; font-size:13px; margin-top:10px; }}
.bubble-chart {{ height:260px; position:relative; border-left:1px solid #D9DDE5; border-bottom:1px solid #D9DDE5; margin: 8px 28px 22px 44px; background: linear-gradient(90deg, transparent 49.8%, #ECECEC 50%, transparent 50.2%), linear-gradient(0deg, transparent 49.8%, #ECECEC 50%, transparent 50.2%); }}
.axis-y {{ position:absolute; left:-42px; top:0; height:100%; display:flex; flex-direction:column; justify-content:space-between; font-size:12px; color:#6B7280; }}
.axis-x {{ position:absolute; left:0; right:0; bottom:-24px; display:flex; justify-content:space-between; font-size:12px; color:#6B7280; }}
.bubble {{ position:absolute; transform:translate(-50%, -50%); border-radius:50%; display:flex; align-items:center; justify-content:center; text-align:center; color:#333; font-size:12px; font-weight:800; box-shadow:0 8px 20px rgba(0,0,0,.12); }}
.b1 {{ width:55px; height:55px; background:#FF6B54; color:#fff; left:78%; top:18%; }}
.b2 {{ width:52px; height:52px; background:#FFB038; left:53%; top:45%; }}
.b3 {{ width:50px; height:50px; background:#FFA726; left:74%; top:58%; }}
.b4 {{ width:38px; height:38px; background:#75D982; left:18%; top:72%; }}
.b5 {{ width:36px; height:36px; background:#75D982; left:22%; top:86%; }}
.timeline-svg {{ width:100%; height:260px; }}
.issue-list {{ display:flex; flex-direction:column; gap:10px; }}
.issue-item {{ display:grid; grid-template-columns: 62px minmax(0,1fr); align-items:start; gap:12px; border:1px solid #ECECEC; border-radius:14px; padding:14px 16px; background:#fff; }}
.priority {{ display:inline-flex; align-items:center; justify-content:center; color:#fff; font-size:13px; font-weight:900; border-radius:10px; padding:8px 10px; }}
.p-high {{ background:#FF5945; }} .p-mid {{ background:#FF9800; }} .p-low {{ background:#5FCB7B; }}
.issue-title {{ font-weight:850; font-size:15px; color:#222; margin-bottom:5px; line-height:1.35; word-break:keep-all; overflow-wrap:break-word; }}
.issue-desc {{ font-size:12px; color:#6B7280; line-height:1.45; word-break:keep-all; overflow-wrap:break-word; }}
.issue-meta {{ display:flex; align-items:center; flex-wrap:wrap; gap:8px; margin-top:10px; }}
.count-box {{ display:inline-flex; align-items:center; gap:4px; color:#6B7280; font-size:12px; background:#FAFAFB; border:1px solid #ECECEC; border-radius:9px; padding:5px 8px; white-space:nowrap; }}
.count-box b {{ font-size:16px; color:#1F2328; }}
.tag {{ display:inline-block; padding:5px 8px; border-radius:8px; background:#F4F6F8; color:#4B5563; font-size:12px; font-weight:700; margin:2px 2px; }}
.tag-orange {{ background:#FFF1E7; color:#E35F00; border:1px solid #FFD6BC; }}
.tag-green {{ background:#E7F7EC; color:#2E8A4B; }}
.watch-item {{ display:grid; grid-template-columns: 26px 1fr 46px; gap:8px; align-items:start; padding:10px 0; border-bottom:1px solid #F0F0F0; }}
.num {{ display:inline-flex; align-items:center; justify-content:center; width:20px; height:20px; border-radius:6px; background:#FF7900; color:#fff; font-size:12px; font-weight:900; }}
.watch-title {{ font-size:14px; font-weight:850; color:#222; line-height:1.35; word-break:keep-all; overflow-wrap:break-word; }}
.watch-source {{ color:#8A8F98; font-size:12px; margin-top:3px; }}
.watch-time {{ color:#6B7280; font-size:12px; text-align:right; }}

.pill-row {{ display:flex; align-items:center; gap:8px; flex-wrap:wrap; margin-bottom:16px; }}
.field-pill {{ display:inline-flex; align-items:center; gap:6px; padding:9px 12px; border-radius:10px; border:1px solid #F2D2BE; background:#FFF8F3; color:#5B4638; font-size:12px; font-weight:800; }}
.field-pill.active {{ border-color:var(--orange); color:var(--orange); background:#fff; }}

.field-button-guide {{ color:#6B7280; font-size:13px; margin: 2px 0 10px 0; }}
.field-button-wrap {{ margin-bottom: 10px; }}
div[data-testid="stHorizontalBlock"] .stButton > button {{ border-radius: 12px; border: 1px solid #F2D2BE; background:#FFF8F3; color:#5B4638; min-height:44px; font-weight:800; box-shadow:none; }}
div[data-testid="stHorizontalBlock"] .stButton > button:hover {{ border-color: var(--orange); color: var(--orange); background:#FFFFFF; }}
div[data-testid="stHorizontalBlock"] .stButton > button[kind="primary"] {{ background:#FFFFFF !important; color: var(--orange) !important; border:1.5px solid var(--orange) !important; box-shadow:0 6px 14px rgba(243,115,33,.12); }}

.search-row {{ display:grid; grid-template-columns: 1.25fr .78fr .46fr .55fr; gap:12px; align-items:center; margin: 8px 0 16px 0; }}
.fake-input {{ height:44px; border:1px solid #E5E7EB; border-radius:12px; background:#fff; display:flex; align-items:center; padding:0 14px; color:#6B7280; font-size:13px; }}
.news-table {{ border:1px solid #EBECEF; border-radius:16px; overflow:hidden; background:#fff; }}
.news-header, .news-row {{ display:grid; grid-template-columns: 34px 1.72fr .58fr .72fr .72fr 1.05fr 42px; gap:10px; align-items:center; }}
.news-header {{ background:#FAFAFB; color:#5D6673; font-weight:850; font-size:13px; padding:12px 14px; border-bottom:1px solid #EBECEF; }}
.news-row {{ padding:11px 14px; border-bottom:1px solid #F0F1F3; min-height:62px; }}
.news-row:last-child {{ border-bottom:0; }}
.check {{ width:16px; height:16px; border:1px solid #D9DDE5; border-radius:5px; }}
.news-title {{ font-size:14px; font-weight:850; color:#222; line-height:1.35; }}
.news-summary {{ font-size:12px; color:#6B7280; margin-top:3px; line-height:1.35; }}
.news-source, .news-date {{ font-size:12px; color:#4B5563; }}
.link-icon {{ width:24px; height:24px; border:1px solid #E4E7EB; border-radius:8px; display:flex; align-items:center; justify-content:center; color:#4B5563; text-decoration:none; font-weight:900; }}
.pagination {{ display:flex; justify-content:space-between; align-items:center; padding-top:14px; color:#6B7280; font-size:13px; }}
.page-btns {{ display:flex; align-items:center; gap:6px; }}
.page-btn {{ border:1px solid #E5E7EB; border-radius:8px; padding:8px 12px; background:#fff; color:#4B5563; font-weight:800; }}
.page-btn.active {{ color:var(--orange); border-color:var(--orange); background:#FFF8F3; }}

@media (max-width: 1200px) {{
  .kpi-grid {{ grid-template-columns: repeat(2, 1fr); }}
  .panel-grid-top, .panel-grid-bottom, .search-row {{ grid-template-columns: 1fr; }}
  .news-header, .news-row {{ grid-template-columns: 24px 1fr; }}
  .hide-mobile {{ display:none; }}
}}

.empty-state {{ background:#FFF8F3; border:1px dashed #F6C7A8; border-radius:14px; padding:18px; color:#6B4B38; line-height:1.6; font-size:14px; }}
.link-icon.disabled {{ color:#C4C7CC; background:#FAFAFA; }}
.watch-title a:hover, .issue-title a:hover, .news-title a:hover {{ color: var(--orange) !important; text-decoration: underline !important; }}
</style>
"""
    st.markdown(css, unsafe_allow_html=True)


def render_sidebar(logs: pd.DataFrame) -> Tuple[date, date, List[str], List[str], bool]:
    st.sidebar.markdown(
        """
<div class="sidebar-brand">
  <div class="logo-row"><span class="logo-mark"></span><span class="logo-text">Hanwha</span></div>
  <div class="brand-title">Hydrogen News<br/>Dashboard</div>
  <div class="brand-subtitle">Google News RSS 기반 수동 수집형</div>
</div>
""",
        unsafe_allow_html=True,
    )

    st.sidebar.markdown('<div class="side-section-title">▣ 기간 선택</div>', unsafe_allow_html=True)
    default_range = (today_kst() - timedelta(days=6), today_kst())
    date_range = st.sidebar.date_input("기간", value=default_range, label_visibility="collapsed")
    if isinstance(date_range, tuple) and len(date_range) == 2:
        start_d, end_d = date_range
    else:
        start_d = today_kst() - timedelta(days=6)
        end_d = today_kst()
    if start_d > end_d:
        start_d, end_d = end_d, start_d

    st.sidebar.markdown('<div class="side-section-title">⌕ 키워드 선택</div>', unsafe_allow_html=True)
    keyword_filters = st.sidebar.multiselect(
        "키워드",
        BASE_KEYWORDS,
        default=["수소", "암모니아", "청정수소"],
        label_visibility="collapsed",
        placeholder="키워드 검색",
    )

    st.sidebar.markdown('<div class="side-section-title">▦ 분야 선택</div>', unsafe_allow_html=True)
    selected_fields = st.sidebar.multiselect(
        "분야",
        FIELD_ORDER,
        default=[],
        label_visibility="collapsed",
        placeholder="전체 분야",
    )

    st.sidebar.markdown(
        """
<div class="side-info"><b>ⓘ 수동 수집 방식 안내</b><br/>본 대시보드는 자동 수집 기능이 없습니다.<br/>원하는 시점에 직접 뉴스를 수집해주세요.</div>
""",
        unsafe_allow_html=True,
    )
    clicked = st.sidebar.button("↧  뉴스 수집", use_container_width=True)

    # 최근 수집 기록 표시
    log_html = ['<div class="side-log"><div class="side-log-title">◷ 최근 수집 기록</div>']
    if logs is not None and not logs.empty:
        temp = logs.tail(5).iloc[::-1]
        for _, row in temp.iterrows():
            started = format_dt(row.get("started_at"))
            status = str(row.get("status", "성공"))
            cls = "status-ok" if status == "성공" else "status-fail"
            log_html.append(f'<div class="log-row"><span>{html.escape(started)}</span><span class="{cls}">{html.escape(status)}</span></div>')
    else:
        log_html.append('<div class="log-row"><span>수집 기록 없음</span><span class="status-fail">대기</span></div>')
    log_html.append('<div class="log-row" style="margin-top:8px;color:#555;"><span>최근 5건 표시</span><span></span></div></div>')
    st.sidebar.markdown("".join(log_html), unsafe_allow_html=True)
    st.sidebar.markdown('<div class="side-footer">ⓒ 2024 Hanwha Group</div>', unsafe_allow_html=True)
    return start_d, end_d, selected_fields, keyword_filters, clicked


def metric_counts(df: pd.DataFrame) -> Dict[str, int]:
    total = len(df)
    today = today_kst()
    if df.empty:
        return {"total": 0, "today": 0, "recent7": 0, "high": 0, "policy": 0, "tech": 0, "grid": 0}
    dates = pd.to_datetime(df["published_at"], errors="coerce").dt.date
    return {
        "total": total,
        "today": int((dates == today).sum()),
        "recent7": int((dates >= today - timedelta(days=6)).sum()),
        "high": int((df["importance"] == "높음").sum()),
        "policy": int(df["field"].isin(["청정수소 입찰시장"]).sum()),
        "tech": int(df["field"].isin(["암모니아 크래킹", "청정수소"]).sum()),
        "grid": int(df["field"].isin(["전력계통", "계통 포화"]).sum()),
    }


def render_kpi_grid(counts: Dict[str, int]) -> str:
    """상단 KPI 카드를 실제 뉴스목록 필터 이동 링크로 표시한다.
    Streamlit 내부 상태 이동은 query parameter(kpi)를 읽어 처리한다.
    """
    cards = [
        ("☆", "중요 이슈 (높음)", f"{counts.get('high', 0):,}건", "클릭 시 높음 등급 기사", "high"),
        ("⚖", "정책/입찰 이슈", f"{counts.get('policy', 0):,}건", "클릭 시 입찰시장 기사", "policy"),
        ("⚡", "기술 이슈", f"{counts.get('tech', 0):,}건", "클릭 시 청정수소·크래킹 기사", "tech"),
        ("△", "계통 리스크", f"{counts.get('grid', 0):,}건", "클릭 시 전력계통·계통 포화 기사", "grid"),
    ]
    html_cards = ['<div class="kpi-grid">']
    for icon, label, value, sub, mode in cards:
        html_cards.append(
            f"""
<a class=\"kpi-card kpi-clickable\" href=\"?kpi={html.escape(mode)}\" target=\"_self\" title=\"{html.escape(label)} 뉴스목록으로 이동\">
  <div class=\"kpi-icon\">{icon}</div>
  <div><div class=\"kpi-label\">{html.escape(label)}</div><div class=\"kpi-value\">{html.escape(value)}</div><div class=\"kpi-sub\">{html.escape(sub)}</div></div>
</a>
"""
        )
    html_cards.append("</div>")
    return "".join(html_cards)

def render_timeline_svg(df: pd.DataFrame) -> str:
    # 최근 14일 카운트 라인 차트 SVG
    end = today_kst()
    days = [end - timedelta(days=i) for i in range(13, -1, -1)]
    if df.empty:
        vals = [0] * 14
    else:
        dates = pd.to_datetime(df["published_at"], errors="coerce").dt.date
        vals = [int((dates == d).sum()) for d in days]
    maxv = max(max(vals), 1)
    w, h = 420, 240
    pad_l, pad_r, pad_t, pad_b = 36, 14, 20, 36
    xspan = w - pad_l - pad_r
    yspan = h - pad_t - pad_b
    pts = []
    for i, v in enumerate(vals):
        x = pad_l + (xspan * i / max(1, len(vals) - 1))
        y = pad_t + yspan * (1 - v / maxv)
        pts.append((x, y, v))
    polyline = " ".join(f"{x:.1f},{y:.1f}" for x, y, _ in pts)
    area = f"{pad_l},{h-pad_b} " + polyline + f" {w-pad_r},{h-pad_b}"
    circles = "".join(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="3.5" fill="{HANWHA_ORANGE}" />' for x, y, _ in pts)
    grid = "".join(
        f'<line x1="{pad_l}" y1="{pad_t + yspan*i/4:.1f}" x2="{w-pad_r}" y2="{pad_t + yspan*i/4:.1f}" stroke="#ECECEC" stroke-width="1" />'
        for i in range(5)
    )
    labels = "".join(
        f'<text x="{pad_l + xspan*i/3:.1f}" y="{h-12}" fill="#6B7280" font-size="11" text-anchor="middle">{days[min(i*4,13)].strftime("%m-%d")}</text>'
        for i in range(4)
    )
    peak_idx = max(range(len(vals)), key=lambda i: vals[i]) if vals else 0
    px, py, pv = pts[peak_idx]
    callout = ""
    if pv > 0:
        callout = f'''
<rect x="{max(40, px-37):.1f}" y="{max(8, py-48):.1f}" width="74" height="38" rx="8" fill="#FFF5EC" stroke="{HANWHA_ORANGE}" />
<text x="{px:.1f}" y="{max(25, py-31):.1f}" fill="{HANWHA_ORANGE}" font-size="12" font-weight="800" text-anchor="middle">{days[peak_idx].strftime("%m/%d")}</text>
<text x="{px:.1f}" y="{max(41, py-15):.1f}" fill="{HANWHA_ORANGE}" font-size="12" font-weight="800" text-anchor="middle">이슈 급증</text>
'''
    return f'''
<svg class="timeline-svg" viewBox="0 0 {w} {h}" preserveAspectRatio="none">
  {grid}
  <polygon points="{area}" fill="#FFF0E5" opacity="0.95" />
  <polyline points="{polyline}" fill="none" stroke="{HANWHA_ORANGE}" stroke-width="3" stroke-linecap="round" stroke-linejoin="round" />
  {circles}
  {labels}
  <text x="{pad_l}" y="13" fill="#6B7280" font-size="11">이슈 수 (건)</text>
  {callout}
</svg>
'''


def issue_cluster_html(df: pd.DataFrame) -> str:
    """분야별 실제 기사 수/높음 비율을 기반으로 버블 클러스터를 만든다."""
    if df.empty:
        bubbles = ''
    else:
        data = []
        for field in FIELD_ORDER:
            sub = df[df["field"] == field].copy()
            cnt = len(sub)
            if cnt == 0:
                continue
            high = int((sub["importance"] == "높음").sum())
            mid = int((sub["importance"] == "중간").sum())
            risk_score = (high * 2 + mid) / max(cnt, 1)
            data.append((field, cnt, risk_score))
        data = sorted(data, key=lambda x: (x[2], x[1]), reverse=True)[:5]
        max_cnt = max([x[1] for x in data], default=1)
        pos = [(78, 22), (56, 42), (74, 60), (28, 72), (22, 86)]
        colors = ["#FF5945", "#FFA726", "#FFB038", "#75D982", "#9ADCA2"]
        parts = []
        for i, (field, cnt, risk_score) in enumerate(data):
            x, y = pos[i]
            size = 38 + int(28 * cnt / max_cnt)
            label = html.escape(field).replace(" ", "<br/>")
            text_color = "#fff" if i == 0 else "#333"
            parts.append(
                f'<div class="bubble" style="left:{x}%;top:{y}%;width:{size}px;height:{size}px;background:{colors[i]};color:{text_color};">{label}<br/><span style="font-size:10px;">{cnt:,}건</span></div>'
            )
        bubbles = "".join(parts)
    if not bubbles:
        bubbles = '<div style="position:absolute;left:50%;top:50%;transform:translate(-50%,-50%);color:#6B7280;font-size:13px;text-align:center;">수집된 실제 기사 없음<br/>뉴스 수집 후 표시됩니다.</div>'
    return f"""
<div class="bubble-chart">
  <div class="axis-y"><span>높음</span><span>중간</span><span>낮음</span></div>
  <div class="axis-x"><span>낮음</span><span>중간</span><span>높음</span></div>
  {bubbles}
</div>
<div style="text-align:center;color:#6B7280;font-size:12px;margin-top:-4px;">시급성 · 영향도는 실제 RSS 기사 수와 중요도 분류를 단순 환산한 참고값입니다.</div>
"""

def issue_rows_html(df: pd.DataFrame, limit: int = 4) -> str:
    if df.empty:
        return """
<div class="empty-state">
  <b>수집된 실제 이슈 기사가 없습니다.</b><br/>
  좌측 조건을 확인한 뒤 [뉴스 수집] 버튼을 눌러 Google News RSS에서 실제 기사를 수집해주십시오.<br/>
  샘플 기사는 표시하지 않습니다.
</div>
"""
    temp = df.copy()
    temp["importance_rank"] = temp["importance"].map({"높음": 0, "중간": 1, "낮음": 2}).fillna(3)
    temp = temp.sort_values(["importance_rank", "published_at_dt"], ascending=[True, False]).head(limit)
    rows = ['<div class="issue-list">']
    for _, row in temp.iterrows():
        imp = str(row.get("importance", "중간"))
        cls = "p-high" if imp == "높음" else "p-mid" if imp == "중간" else "p-low"
        title = safe_text(row.get("title"), 62)
        summary = safe_text(row.get("summary"), 126)
        field = safe_text(row.get("field"), 18)
        link = normalize_link(row.get("link", ""))
        linked_title = f'<a href="{html.escape(link)}" target="_blank" rel="noopener noreferrer" style="color:#222;text-decoration:none;">{html.escape(title)} ↗</a>' if link else html.escape(title)
        keywords = [k.strip() for k in safe_text(row.get("keyword")).split(",") if k.strip()][:2]
        kw_html = "".join(f'<span class="tag tag-green">{html.escape(k)}</span>' for k in keywords)
        rows.append(
            f"""
<div class="issue-item">
  <div><span class="priority {cls}">{html.escape(imp)}</span></div>
  <div>
    <div class="issue-title">{linked_title}</div>
    <div class="issue-desc">{html.escape(summary)}</div>
    <div class="issue-meta">
      <span class="count-box">실제 RSS 기사 <b>1건</b></span>
      <span class="tag tag-orange">{html.escape(field)}</span>
      {kw_html}
    </div>
  </div>
</div>
"""
        )
    rows.append('</div>')
    return "".join(rows)

def watchlist_html(df: pd.DataFrame, limit: int = 5) -> str:
    if df.empty:
        return """
<div class="empty-state">
  <b>뉴스 워치리스트가 비어 있습니다.</b><br/>
  실제 RSS 수집 후 주요 기사만 표시됩니다.
</div>
"""
    temp = df.copy()
    temp["importance_rank"] = temp["importance"].map({"높음": 0, "중간": 1, "낮음": 2}).fillna(3)
    temp = temp.sort_values(["importance_rank", "published_at_dt"], ascending=[True, False]).head(limit)
    rows = []
    for i, (_, row) in enumerate(temp.iterrows(), 1):
        title = safe_text(row.get("title"), 42)
        field = safe_text(row.get("field"), 12)
        source = safe_text(row.get("source"), 16)
        t = format_dt(row.get("published_at"))[-5:]
        link = normalize_link(row.get("link", ""))
        linked_title = f'<a href="{html.escape(link)}" target="_blank" rel="noopener noreferrer" style="color:#222;text-decoration:none;">{html.escape(title)}</a>' if link else html.escape(title)
        link_html = f'<a class="link-icon" href="{html.escape(link)}" target="_blank" rel="noopener noreferrer">↗</a>' if link else ''
        rows.append(
            f"""
<div class="watch-item">
  <div class="num">{i}</div>
  <div><div class="watch-title">{linked_title}</div><div><span class="tag tag-orange">{html.escape(field)}</span></div><div class="watch-source">{html.escape(source)}</div></div>
  <div class="watch-time">{html.escape(t)} {link_html}</div>
</div>
"""
        )
    return "".join(rows)

def render_issue_page(df: pd.DataFrame) -> None:
    counts = metric_counts(df)
    high = int((df["importance"] == "높음").sum()) if not df.empty else 0
    mid = int((df["importance"] == "중간").sum()) if not df.empty else 0
    low = int((df["importance"] == "낮음").sum()) if not df.empty else 0
    total_issue = max(high + mid + low, 1)

    top_html = f"""
<div class="issue-page">
  <div class="top-note"><div class="note-pill"><span class="icon-badge">i</span> 뉴스 수집은 사용자가 직접 수행하는 수동 방식입니다.</div></div>
  {render_kpi_grid(counts)}
  <div class="panel-grid-top">
    <div class="card">
      <div class="card-title-row"><div class="card-title">중요도 등급 분포</div></div>
      <div class="donut-wrap">
        <div class="donut"><div class="donut-center"><small>전체 이슈</small><div style="font-size:24px;">{total_issue:,}건</div></div></div>
        <div>
          <div class="legend-row"><span class="dot" style="background:#FF5945"></span><span>높음</span><b>{high:,}건 ({high/total_issue:.1%})</b></div>
          <div class="legend-row"><span class="dot" style="background:#FFA726"></span><span>중간</span><b>{mid:,}건 ({mid/total_issue:.1%})</b></div>
          <div class="legend-row"><span class="dot" style="background:#5FCB7B"></span><span>낮음</span><b>{low:,}건 ({low/total_issue:.1%})</b></div>
        </div>
      </div>
      <div class="alert-note"><span class="icon-badge">i</span> 실제 RSS 기사 제목·요약의 키워드를 기준으로 중요도를 자동 분류합니다.</div>
    </div>
    <div class="card">
      <div class="card-title-row"><div class="card-title">분야별 주요 이슈 클러스터</div></div>
      {issue_cluster_html(df)}
    </div>
    <div class="card">
      <div class="card-title-row"><div class="card-title">최근 이슈 급증 타임라인 <span style="font-size:12px;color:#6B7280;">(최근 14일)</span></div></div>
      {render_timeline_svg(df)}
    </div>
  </div>
</div>
"""
    render_html(top_html)

    render_html('<div class="card" style="margin:14px 0;"><div class="card-title">분야별 뉴스 전환</div></div>')
    render_issue_field_buttons(df)

    left, right = st.columns([1.65, 0.9], gap="medium")
    with left:
        render_html(f"""
<div class="card">
  <div class="card-title-row"><div class="card-title">모니터링 중인 중요 이슈</div></div>
  {issue_rows_html(df, limit=4)}
</div>
""")
        c1, c2 = st.columns([1, 1])
        with c1:
            if st.button("전체 중요 이슈 보기", key="btn_all_important", use_container_width=True):
                go_news("important", "전체")
        with c2:
            if st.button("높음 등급만 보기", key="btn_high_only", use_container_width=True):
                go_news("high", "전체")
    with right:
        render_html(f"""
<div class="card">
  <div class="card-title-row"><div class="card-title">뉴스 워치리스트 <span style="font-size:12px;color:#6B7280;">(주요 기사)</span></div></div>
  {watchlist_html(df, limit=5)}
</div>
""")
        if st.button("전체 워치리스트 보기", key="btn_all_watchlist", use_container_width=True):
            go_news("watchlist", "전체")

    render_html('<div class="info-strip"><span class="icon-badge">i</span><b>안내</b> 화면의 전환/더보기/전체보기는 모두 실제 RSS 수집 데이터 기준으로 작동합니다. 샘플 기사는 표시하지 않습니다.</div>')

def field_pills_html(df: pd.DataFrame, active_field: str) -> str:
    total = len(df)
    items = [f'<span class="field-pill {"active" if active_field == "전체" else ""}">전체&nbsp;&nbsp;{total:,}건</span>']
    for field in FIELD_ORDER:
        cnt = int((df["field"] == field).sum()) if not df.empty else 0
        icon = FIELD_CONFIG[field]["icon"]
        active = "active" if active_field == field else ""
        items.append(f'<span class="field-pill {active}">{icon} {html.escape(field)}&nbsp;&nbsp;{cnt:,}건</span>')
    return '<div class="pill-row">' + "".join(items) + '</div>'


def normalize_link(link: object) -> str:
    """RSS entry.link를 클릭 가능한 절대 URL로 보정한다.
    Google News RSS가 상대경로를 반환하는 경우도 처리한다.
    """
    value = str(link or "").strip()
    value = html.unescape(value)
    if not value or value == "#":
        return ""
    if value.startswith("//"):
        value = "https:" + value
    elif value.startswith("./"):
        value = "https://news.google.com/" + value[2:]
    elif value.startswith("/"):
        value = "https://news.google.com" + value
    if not re.match(r"^https?://", value):
        return ""
    return value

def news_rows_html(page_df: pd.DataFrame) -> str:
    rows = [
        """
<div class="news-table">
  <div class="news-header">
    <div><span class="check"></span></div><div>뉴스 제목 / 요약</div><div class="hide-mobile">출처</div><div class="hide-mobile">발행일시 (KST)</div><div class="hide-mobile">분야</div><div class="hide-mobile">키워드</div><div class="hide-mobile">링크</div>
  </div>
"""
    ]
    if page_df.empty:
        rows.append('<div class="empty-state" style="margin:14px;"><b>표시할 실제 기사가 없습니다.</b><br/>좌측 조건을 조정하거나 [뉴스 수집] 버튼으로 실제 Google News RSS 기사를 먼저 수집해주십시오.</div>')
        rows.append("</div>")
        return "".join(rows)
    for _, row in page_df.iterrows():
        title = safe_text(row.get("title"), 72)
        summary = safe_text(row.get("summary"), 104)
        source = safe_text(row.get("source"), 18)
        dt = format_dt(row.get("published_at"))
        field = safe_text(row.get("field"), 14)
        link = normalize_link(row.get("link", ""))
        title_html = f'<a href="{html.escape(link)}" target="_blank" rel="noopener noreferrer" style="color:#222;text-decoration:none;">{html.escape(title)}</a>' if link else html.escape(title)
        link_html = f'<a class="link-icon" href="{html.escape(link)}" target="_blank" rel="noopener noreferrer" title="기사 열기">↗</a>' if link else '<span class="link-icon disabled">-</span>' 
        keywords = [k.strip() for k in safe_text(row.get("keyword")).split(",") if k.strip()][:3]
        tags = "".join(f'<span class="tag">{html.escape(k)}</span>' for k in keywords)
        rows.append(
            f"""
  <div class="news-row">
    <div><span class="check"></span></div>
    <div><div class="news-title">{title_html}</div><div class="news-summary">{html.escape(summary)}</div></div>
    <div class="news-source hide-mobile">{html.escape(source)}</div>
    <div class="news-date hide-mobile">{html.escape(dt)}</div>
    <div class="hide-mobile"><span class="tag tag-orange">{html.escape(field)}</span></div>
    <div class="hide-mobile">{tags}</div>
    <div class="hide-mobile">{link_html}</div>
  </div>
"""
        )
    rows.append("</div>")
    return "".join(rows)

def render_field_card_buttons(df: pd.DataFrame) -> str:
    # 뉴스목록 분야 전환용 실제 Streamlit 버튼. 현재 선택값은 session_state에 저장.
    fields = ["전체"] + FIELD_ORDER
    if "active_news_field" not in st.session_state:
        st.session_state.active_news_field = "전체"
    st.markdown('<div class="field-button-guide">분야 카드 버튼을 누르면 해당 분야 뉴스목록으로 즉시 전환됩니다.</div>', unsafe_allow_html=True)
    for row_start in (0, 4):
        cols = st.columns(4)
        for col, field in zip(cols, fields[row_start:row_start + 4]):
            cnt = len(df) if field == "전체" else int((df["field"] == field).sum()) if not df.empty else 0
            icon = "●" if field == "전체" else str(FIELD_CONFIG[field]["icon"])
            label = f"{icon} {field}  {cnt:,}건"
            with col:
                if st.button(label, key=f"field_card_{field}", use_container_width=True, type="primary" if st.session_state.active_news_field == field else "secondary"):
                    st.session_state.active_news_field = field
                    st.session_state.news_view_mode = "normal" if field == "전체" else "field"
                    st.session_state.news_page_no = 1
                    st.rerun()
    return st.session_state.active_news_field



def _get_query_value(key: str) -> str:
    """Streamlit 버전에 따라 query parameter 읽기 방식을 호환 처리한다."""
    try:
        val = st.query_params.get(key)
        if isinstance(val, list):
            return str(val[0]) if val else ""
        return str(val) if val is not None else ""
    except Exception:
        try:
            params = st.experimental_get_query_params()
            vals = params.get(key, [])
            return str(vals[0]) if vals else ""
        except Exception:
            return ""


def _clear_query_values() -> None:
    """KPI 링크 처리 후 query parameter를 제거해 반복 이동을 방지한다."""
    try:
        st.query_params.clear()
        return
    except Exception:
        pass
    try:
        st.experimental_set_query_params()
    except Exception:
        pass


def process_kpi_query_action() -> None:
    """KPI 카드 클릭으로 들어온 query parameter를 뉴스목록 필터 상태로 변환한다."""
    kpi = _get_query_value("kpi")
    if not kpi:
        return
    mapping = {
        "high": ("high", "전체"),
        "policy": ("policy", "전체"),
        "tech": ("tech", "전체"),
        "grid": ("grid", "전체"),
    }
    if kpi in mapping:
        mode, field = mapping[kpi]
        st.session_state.current_view = "뉴스목록"
        st.session_state.news_view_mode = mode
        st.session_state.active_news_field = field
        st.session_state.news_page_no = 1
    _clear_query_values()
    st.rerun()

def go_news(mode: str = "normal", field: str = "전체") -> None:
    st.session_state.current_view = "뉴스목록"
    st.session_state.news_view_mode = mode
    st.session_state.active_news_field = field
    st.session_state.news_page_no = 1
    st.rerun()


def render_issue_field_buttons(df: pd.DataFrame) -> None:
    st.markdown('<div class="field-button-guide">분야별 실제 수집 기사로 바로 이동합니다.</div>', unsafe_allow_html=True)
    fields = ["전체"] + FIELD_ORDER
    for row_start in (0, 4):
        cols = st.columns(4)
        for col, field in zip(cols, fields[row_start:row_start + 4]):
            cnt = len(df) if field == "전체" else int((df["field"] == field).sum()) if not df.empty else 0
            icon = "●" if field == "전체" else str(FIELD_CONFIG[field]["icon"])
            with col:
                if st.button(f"{icon} {field}  {cnt:,}건", key=f"issue_field_go_{field}", use_container_width=True):
                    go_news("normal" if field == "전체" else "field", field)

def render_news_page(df: pd.DataFrame) -> None:
    render_html('<div class="top-note"><div class="note-pill"><span class="icon-badge">i</span> 뉴스 수집은 사용자가 직접 수행하는 수동 방식입니다.</div></div>')

    active_field = render_field_card_buttons(df)
    view_df = df.copy()

    mode = st.session_state.get("news_view_mode", "normal")
    mode_label = "전체 뉴스"
    # KPI 카드에서 넘어온 전용 모드는 분야 필터보다 우선 적용한다.
    if mode == "policy":
        view_df = view_df[view_df["field"].isin(["청정수소 입찰시장"])].copy()
        mode_label = "정책/입찰 이슈"
    elif mode == "tech":
        view_df = view_df[view_df["field"].isin(["청정수소", "암모니아 크래킹"])].copy()
        mode_label = "기술 이슈"
    elif mode == "grid":
        view_df = view_df[view_df["field"].isin(["전력계통", "계통 포화"])].copy()
        mode_label = "계통 리스크"
    else:
        if active_field != "전체":
            view_df = view_df[view_df["field"] == active_field].copy()
            mode_label = f"{active_field} 분야 뉴스"
        if mode in ["important", "watchlist"]:
            view_df = view_df[view_df["importance"].isin(["높음", "중간"])].copy()
            mode_label = "전체 워치리스트" if mode == "watchlist" else "전체 중요 이슈"
        elif mode == "high":
            view_df = view_df[view_df["importance"] == "높음"].copy()
            mode_label = "높음 등급 이슈"

    render_html(field_pills_html(df, active_field))
    render_html(f'<div class="info-strip" style="margin-bottom:12px;"><span class="icon-badge">i</span><b>{html.escape(mode_label)}</b> 현재 화면은 실제 RSS 수집 기사만 대상으로 표시합니다.</div>')

    c1, c2, c3, c4 = st.columns([1.4, 0.75, 0.5, 0.42])
    with c1:
        search_term = st.text_input("검색", placeholder="뉴스 제목, 요약, 키워드 검색", label_visibility="collapsed")
    with c2:
        st.markdown(f'<div class="fake-input">현재 선택 기간 기준 &nbsp; ▣</div>', unsafe_allow_html=True)
    with c3:
        sort = st.selectbox("정렬", ["최신순", "오래된순", "중요도순"], label_visibility="collapsed")
    with c4:
        if st.button("↻ 새로고침", use_container_width=True):
            load_news_data_cached.clear()
            st.rerun()

    if search_term:
        pattern = re.escape(search_term)
        view_df = view_df[
            view_df["title"].fillna("").str.contains(pattern, case=False, regex=True)
            | view_df["summary"].fillna("").str.contains(pattern, case=False, regex=True)
            | view_df["keyword"].fillna("").str.contains(pattern, case=False, regex=True)
        ].copy()
    if "importance_rank" not in view_df.columns:
        view_df["importance_rank"] = view_df["importance"].map({"높음": 0, "중간": 1, "낮음": 2}).fillna(3)
    if sort == "오래된순":
        view_df = view_df.sort_values("published_at_dt", ascending=True)
    elif sort == "중요도순":
        view_df = view_df.sort_values(["importance_rank", "published_at_dt"], ascending=[True, False])
    else:
        if mode in ["important", "watchlist", "high"]:
            view_df = view_df.sort_values(["importance_rank", "published_at_dt"], ascending=[True, False])
        else:
            view_df = view_df.sort_values("published_at_dt", ascending=False)

    per_page = 15
    total = len(view_df)
    total_pages = max(1, math.ceil(total / per_page))
    if "news_page_no" not in st.session_state:
        st.session_state.news_page_no = 1
    st.session_state.news_page_no = max(1, min(st.session_state.news_page_no, total_pages))

    render_html(f'<div style="display:flex;justify-content:flex-end;color:#6B7280;font-size:13px;margin:6px 0 10px 0;">총 {total:,}건 중 페이지당 15건 표시</div>')
    start = (st.session_state.news_page_no - 1) * per_page
    end = start + per_page
    page_df = view_df.iloc[start:end]
    render_html(news_rows_html(page_df))

    pcol1, pcol2 = st.columns([1, 1.4])
    with pcol1:
        render_html(f"<div class='pagination'><span>페이지당&nbsp;&nbsp;<b>15개 표시</b></span><span>{start+1 if total else 0:,} - {min(end,total):,} / {total:,}</span></div>")
    with pcol2:
        b1, b2, b3, b4, b5 = st.columns([0.8, 0.7, 0.7, 0.7, 0.8])
        with b1:
            if st.button("‹ 이전", use_container_width=True, disabled=st.session_state.news_page_no <= 1):
                st.session_state.news_page_no -= 1
                st.rerun()
        cur = st.session_state.news_page_no
        shown = sorted(set([1, cur, min(total_pages, cur + 1)]))[:3]
        cols = [b2, b3, b4]
        for col, pn in zip(cols, shown):
            with col:
                if st.button(f"{pn}", use_container_width=True, type="primary" if pn == cur else "secondary"):
                    st.session_state.news_page_no = pn
                    st.rerun()
        with b5:
            if st.button("다음 ›", use_container_width=True, disabled=st.session_state.news_page_no >= total_pages):
                st.session_state.news_page_no += 1
                st.rerun()


def render_page_switcher() -> None:
    if "current_view" not in st.session_state:
        st.session_state.current_view = "이슈 데이터"
    c1, c2, c3 = st.columns([0.9, 0.9, 4.5])
    with c1:
        if st.button("이슈 데이터", key="top_issue", use_container_width=True, type="primary" if st.session_state.current_view == "이슈 데이터" else "secondary"):
            st.session_state.current_view = "이슈 데이터"
            st.rerun()
    with c2:
        if st.button("뉴스목록", key="top_news", use_container_width=True, type="primary" if st.session_state.current_view == "뉴스목록" else "secondary"):
            st.session_state.current_view = "뉴스목록"
            st.session_state.news_view_mode = st.session_state.get("news_view_mode", "normal")
            st.rerun()
    with c3:
        st.markdown('<div class="note-pill" style="float:right;margin-top:1px;"><span class="icon-badge">i</span> 자동 수집 없음 · 버튼 수집 방식</div>', unsafe_allow_html=True)
    st.markdown('<div style="height:10px;border-bottom:1px solid #ECECEC;margin-bottom:14px;"></div>', unsafe_allow_html=True)


def main() -> None:
    st.set_page_config(page_title="Hydrogen News Dashboard", page_icon="🟠", layout="wide")
    inject_css()
    process_kpi_query_action()

    logs = load_collect_logs()
    start_d, end_d, selected_fields, keyword_filters, clicked = render_sidebar(logs)

    if clicked:
        with st.spinner("Google News RSS에서 뉴스를 수집하는 중입니다..."):
            result = collect_google_news(selected_fields or FIELD_ORDER, keyword_filters, start_d, end_d)
        if result.status == "성공":
            st.toast(f"수집 완료: 수집 {result.collected_count:,}건 / 신규 저장 {result.inserted_count:,}건 / 중복 {result.duplicate_count:,}건", icon="✅")
        else:
            st.error(f"수집 실패: {result.error_message}")
        st.rerun()

    df_all = load_news_data()
    df = filter_df(df_all, start_d, end_d, selected_fields, keyword_filters)

    # st.tabs는 코드에서 강제 전환이 어려우므로, session_state 기반의 실제 전환 버튼으로 구현
    render_page_switcher()
    if st.session_state.get("current_view", "이슈 데이터") == "뉴스목록":
        render_news_page(df)
    else:
        render_issue_page(df)


if __name__ == "__main__":
    main()
