"""Meta Ads MCP server.

MCP server (stdio transport) koji upravlja Meta oglasima preko Graph API-ja.

SIGURNOSNO PRAVILO (ne mijenjati bez izričitog odobrenja vlasnika):
- Svaki objekt koji se kreira (kampanja, adset, oglas, duplikat adseta)
  MORA nastati sa statusom PAUSED. Nikad ACTIVE po defaultu.
- Jedini alat koji smije prebaciti objekt u ACTIVE je `update_status`,
  i on zahtijeva eksplicitnu potvrdu korisnika (confirm=True) pri
  SVAKOM pozivu koji aktivira potrošnju.
"""

import json as _json
import os
from pathlib import Path
from typing import Any

import httpx
from dotenv import load_dotenv
from mcp.server.fastmcp import FastMCP

load_dotenv(Path(__file__).parent / ".env")

ACCESS_TOKEN = os.environ.get("META_ACCESS_TOKEN", "")
GRAPH_API_VERSION = os.environ.get("GRAPH_API_VERSION", "v23.0")
BASE_URL = f"https://graph.facebook.com/{GRAPH_API_VERSION}"

mcp = FastMCP("meta-ads")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _require_token() -> None:
    if not ACCESS_TOKEN:
        raise RuntimeError(
            "META_ACCESS_TOKEN nije postavljen. Dodaj ga u .env fajl "
            "(vidi .env.example) i restartuj MCP server."
        )


def _act(account_id: str) -> str:
    """Normalizuje account ID u oblik 'act_<id>'."""
    account_id = str(account_id).strip()
    return account_id if account_id.startswith("act_") else f"act_{account_id}"


def _raise_graph_error(resp: httpx.Response) -> None:
    try:
        err = resp.json().get("error", {})
        msg = err.get("error_user_msg") or err.get("message", resp.text)
        raise RuntimeError(
            f"Meta Graph API greška (HTTP {resp.status_code}, "
            f"code {err.get('code')}): {msg}"
        )
    except (ValueError, KeyError):
        raise RuntimeError(f"Meta Graph API greška (HTTP {resp.status_code}): {resp.text}")


async def _graph(
    method: str,
    path: str,
    params: dict[str, Any] | None = None,
    files: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Poziv Graph API-ja. `params` idu kao query (GET) ili form data (POST)."""
    _require_token()
    params = {k: v for k, v in (params or {}).items() if v is not None}
    params["access_token"] = ACCESS_TOKEN

    async with httpx.AsyncClient(timeout=120.0) as client:
        if method == "GET":
            resp = await client.get(f"{BASE_URL}/{path}", params=params)
        elif method == "POST":
            resp = await client.post(f"{BASE_URL}/{path}", data=params, files=files)
        elif method == "DELETE":
            resp = await client.delete(f"{BASE_URL}/{path}", params=params)
        else:
            raise ValueError(f"Nepodržana HTTP metoda: {method}")

    if resp.status_code >= 400:
        _raise_graph_error(resp)
    return resp.json()


def _jsonify(value: Any) -> str | None:
    """Dict/list parametre serijalizuje u JSON string za Graph API."""
    if value is None:
        return None
    if isinstance(value, str):
        return value
    return _json.dumps(value)


# ---------------------------------------------------------------------------
# Čitanje
# ---------------------------------------------------------------------------

@mcp.tool()
async def list_ad_accounts() -> dict[str, Any]:
    """Vraća listu svih ad accounta dostupnih ovom tokenu (naziv, ID, status, valuta, potrošnja)."""
    return await _graph("GET", "me/adaccounts", {
        "fields": "name,account_id,account_status,currency,timezone_name,amount_spent,balance",
        "limit": 100,
    })


@mcp.tool()
async def list_campaigns(
    account_id: str,
    effective_status: list[str] | None = None,
    limit: int = 50,
) -> dict[str, Any]:
    """Vraća kampanje za dati ad account.

    Args:
        account_id: Ad account ID (sa ili bez 'act_' prefiksa).
        effective_status: Opcioni filter, npr. ["ACTIVE"] ili ["ACTIVE", "PAUSED"].
        limit: Maksimalan broj rezultata (default 50).
    """
    return await _graph("GET", f"{_act(account_id)}/campaigns", {
        "fields": "id,name,status,effective_status,objective,buying_type,"
                  "daily_budget,lifetime_budget,created_time,start_time,stop_time",
        "effective_status": _jsonify(effective_status),
        "limit": limit,
    })


@mcp.tool()
async def list_adsets(
    account_id: str | None = None,
    campaign_id: str | None = None,
    effective_status: list[str] | None = None,
    limit: int = 50,
) -> dict[str, Any]:
    """Vraća adsetove za ad account ILI za konkretnu kampanju (zadaj jedno od ta dva).

    Args:
        account_id: Ad account ID (sa ili bez 'act_' prefiksa).
        campaign_id: ID kampanje — ako je zadat, listaju se adsetovi te kampanje.
        effective_status: Opcioni filter, npr. ["ACTIVE"].
        limit: Maksimalan broj rezultata (default 50).
    """
    if not account_id and not campaign_id:
        raise ValueError("Zadaj account_id ili campaign_id.")
    parent = campaign_id if campaign_id else _act(account_id)
    return await _graph("GET", f"{parent}/adsets", {
        "fields": "id,name,status,effective_status,campaign_id,optimization_goal,"
                  "billing_event,bid_strategy,daily_budget,lifetime_budget,"
                  "targeting,start_time,end_time,created_time",
        "effective_status": _jsonify(effective_status),
        "limit": limit,
    })


@mcp.tool()
async def list_ads(
    account_id: str | None = None,
    campaign_id: str | None = None,
    adset_id: str | None = None,
    effective_status: list[str] | None = None,
    limit: int = 50,
) -> dict[str, Any]:
    """Vraća oglase za ad account, kampanju ILI adset (zadaj tačno jedno).

    Args:
        account_id: Ad account ID (sa ili bez 'act_' prefiksa).
        campaign_id: ID kampanje.
        adset_id: ID adseta.
        effective_status: Opcioni filter, npr. ["ACTIVE"].
        limit: Maksimalan broj rezultata (default 50).
    """
    parent = adset_id or campaign_id or (_act(account_id) if account_id else None)
    if not parent:
        raise ValueError("Zadaj account_id, campaign_id ili adset_id.")
    return await _graph("GET", f"{parent}/ads", {
        "fields": "id,name,status,effective_status,adset_id,campaign_id,"
                  "creative{id,name},created_time",
        "effective_status": _jsonify(effective_status),
        "limit": limit,
    })


@mcp.tool()
async def get_insights(
    object_id: str,
    level: str = "campaign",
    date_preset: str | None = "last_7d",
    time_range: dict[str, str] | None = None,
    breakdowns: list[str] | None = None,
    limit: int = 100,
) -> dict[str, Any]:
    """Vraća performanse (spend, impressions, clicks, CPM, CPC, CTR, ROAS...) za bilo koji objekt.

    Args:
        object_id: ID objekta — ad account ('act_...' ili goli broj), kampanja, adset ili oglas.
        level: Nivo agregacije: "account", "campaign", "adset" ili "ad".
        date_preset: Npr. "today", "yesterday", "last_7d", "last_14d", "last_30d",
            "this_month", "last_month", "maximum". Ignoriše se ako je zadat time_range.
        time_range: Opcioni raspon: {"since": "YYYY-MM-DD", "until": "YYYY-MM-DD"}.
        breakdowns: Opcione dimenzije, npr. ["age", "gender"] ili ["publisher_platform"].
        limit: Maksimalan broj redova (default 100).
    """
    if object_id.isdigit() and level == "account":
        object_id = _act(object_id)
    params: dict[str, Any] = {
        "level": level,
        "fields": "campaign_name,adset_name,ad_name,spend,impressions,reach,frequency,"
                  "clicks,cpm,cpc,ctr,actions,action_values,cost_per_action_type,"
                  "purchase_roas,website_purchase_roas",
        "breakdowns": ",".join(breakdowns) if breakdowns else None,
        "limit": limit,
    }
    if time_range:
        params["time_range"] = _jsonify(time_range)
    else:
        params["date_preset"] = date_preset
    return await _graph("GET", f"{object_id}/insights", params)


@mcp.tool()
async def get_campaign(campaign_id: str) -> dict[str, Any]:
    """Vraća detalje jedne kampanje po ID-u."""
    return await _graph("GET", campaign_id, {
        "fields": "id,name,status,effective_status,objective,buying_type,special_ad_categories,"
                  "daily_budget,lifetime_budget,budget_remaining,bid_strategy,"
                  "created_time,start_time,stop_time,updated_time",
    })


@mcp.tool()
async def get_adset(adset_id: str) -> dict[str, Any]:
    """Vraća detalje jednog adseta po ID-u (uključujući targeting)."""
    return await _graph("GET", adset_id, {
        "fields": "id,name,status,effective_status,campaign_id,optimization_goal,"
                  "billing_event,bid_strategy,bid_amount,daily_budget,lifetime_budget,"
                  "budget_remaining,targeting,promoted_object,attribution_spec,"
                  "start_time,end_time,created_time,updated_time",
    })


@mcp.tool()
async def get_ad(ad_id: str) -> dict[str, Any]:
    """Vraća detalje jednog oglasa po ID-u."""
    return await _graph("GET", ad_id, {
        "fields": "id,name,status,effective_status,adset_id,campaign_id,"
                  "creative{id,name,object_story_spec},tracking_specs,"
                  "created_time,updated_time",
    })


@mcp.tool()
async def get_creative(creative_id: str) -> dict[str, Any]:
    """Vraća detalje jednog ad creative-a po ID-u (tekst, slika/video, link, CTA)."""
    return await _graph("GET", creative_id, {
        "fields": "id,name,title,body,object_story_spec,asset_feed_spec,"
                  "image_url,image_hash,video_id,thumbnail_url,call_to_action_type,"
                  "link_url,instagram_permalink_url,status",
    })


# ---------------------------------------------------------------------------
# Kreiranje — SVE nastaje kao PAUSED (sigurnosno pravilo)
# ---------------------------------------------------------------------------

@mcp.tool()
async def create_campaign(
    account_id: str,
    name: str,
    objective: str,
    special_ad_categories: list[str] | None = None,
    buying_type: str = "AUCTION",
    daily_budget: int | None = None,
    lifetime_budget: int | None = None,
) -> dict[str, Any]:
    """Kreira novu kampanju — UVIJEK sa statusom PAUSED (sigurnosno pravilo, ne troši novac).

    Za aktivaciju kasnije koristi update_status uz eksplicitnu potvrdu korisnika.

    Args:
        account_id: Ad account ID (sa ili bez 'act_' prefiksa).
        name: Naziv kampanje.
        objective: ODAX cilj, npr. "OUTCOME_SALES", "OUTCOME_LEADS", "OUTCOME_TRAFFIC",
            "OUTCOME_ENGAGEMENT", "OUTCOME_AWARENESS", "OUTCOME_APP_PROMOTION".
        special_ad_categories: Obavezno polje za Meta; [] ako nema posebnih kategorija,
            inače npr. ["HOUSING"], ["CREDIT"], ["EMPLOYMENT"].
        buying_type: "AUCTION" (default) ili "RESERVED".
        daily_budget: Dnevni budžet na nivou kampanje (CBO), u najmanjim jedinicama
            valute (npr. 1000 = 10.00 EUR). Opciono.
        lifetime_budget: Ukupni budžet kampanje u najmanjim jedinicama valute. Opciono.
    """
    return await _graph("POST", f"{_act(account_id)}/campaigns", {
        "name": name,
        "objective": objective,
        "status": "PAUSED",  # sigurnosno pravilo — uvijek PAUSED
        "special_ad_categories": _jsonify(special_ad_categories or []),
        "buying_type": buying_type,
        "daily_budget": daily_budget,
        "lifetime_budget": lifetime_budget,
    })


@mcp.tool()
async def create_adset(
    account_id: str,
    campaign_id: str,
    name: str,
    targeting: dict[str, Any],
    optimization_goal: str,
    billing_event: str = "IMPRESSIONS",
    daily_budget: int | None = None,
    lifetime_budget: int | None = None,
    bid_strategy: str | None = None,
    bid_amount: int | None = None,
    start_time: str | None = None,
    end_time: str | None = None,
    promoted_object: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Kreira novi adset — UVIJEK sa statusom PAUSED (sigurnosno pravilo, ne troši novac).

    Args:
        account_id: Ad account ID (sa ili bez 'act_' prefiksa).
        campaign_id: ID kampanje u koju adset ide.
        name: Naziv adseta.
        targeting: Targeting spec kao objekt, npr.
            {"geo_locations": {"countries": ["HR"]}, "age_min": 25, "age_max": 55}.
        optimization_goal: Npr. "OFFSITE_CONVERSIONS", "LINK_CLICKS", "REACH",
            "LEAD_GENERATION", "LANDING_PAGE_VIEWS".
        billing_event: Obično "IMPRESSIONS" (default).
        daily_budget: Dnevni budžet u najmanjim jedinicama valute (1000 = 10.00 EUR).
            Izostavi ako kampanja koristi CBO.
        lifetime_budget: Ukupni budžet u najmanjim jedinicama valute (zahtijeva end_time).
        bid_strategy: Npr. "LOWEST_COST_WITHOUT_CAP" (default Mete), "COST_CAP".
        bid_amount: Bid cap/cost cap u najmanjim jedinicama valute (uz odgovarajući bid_strategy).
        start_time: ISO 8601, npr. "2026-08-20T00:00:00+0200". Opciono.
        end_time: ISO 8601. Obavezno uz lifetime_budget.
        promoted_object: Npr. {"pixel_id": "...", "custom_event_type": "PURCHASE"}
            za konverzijske adsetove.
    """
    return await _graph("POST", f"{_act(account_id)}/adsets", {
        "campaign_id": campaign_id,
        "name": name,
        "status": "PAUSED",  # sigurnosno pravilo — uvijek PAUSED
        "targeting": _jsonify(targeting),
        "optimization_goal": optimization_goal,
        "billing_event": billing_event,
        "daily_budget": daily_budget,
        "lifetime_budget": lifetime_budget,
        "bid_strategy": bid_strategy,
        "bid_amount": bid_amount,
        "start_time": start_time,
        "end_time": end_time,
        "promoted_object": _jsonify(promoted_object),
    })


@mcp.tool()
async def create_ad_creative(
    account_id: str,
    name: str,
    object_story_spec: dict[str, Any],
    degrees_of_freedom_spec: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Kreira novi ad creative (sadržaj oglasa: tekst, slika/video, link, CTA).

    Creative sam po sebi ne troši novac — ali oglas koji ga koristi nastaje kao PAUSED.

    Args:
        account_id: Ad account ID (sa ili bez 'act_' prefiksa).
        name: Interni naziv creative-a.
        object_story_spec: Spec sadržaja, npr. za link ad sa slikom:
            {"page_id": "<PAGE_ID>",
             "link_data": {"message": "Tekst oglasa", "link": "https://...",
                           "image_hash": "<hash iz upload_image>",
                           "call_to_action": {"type": "LEARN_MORE"}}}
            Za video: {"page_id": "...", "video_data": {"video_id": "...",
                       "image_url": "<thumbnail>", "message": "...",
                       "call_to_action": {"type": "SIGN_UP", "value": {"link": "https://..."}}}}
        degrees_of_freedom_spec: Opciono — kontrola Advantage+ creative optimizacija.
    """
    return await _graph("POST", f"{_act(account_id)}/adcreatives", {
        "name": name,
        "object_story_spec": _jsonify(object_story_spec),
        "degrees_of_freedom_spec": _jsonify(degrees_of_freedom_spec),
    })


@mcp.tool()
async def create_ad(
    account_id: str,
    adset_id: str,
    name: str,
    creative_id: str,
) -> dict[str, Any]:
    """Kreira novi oglas — UVIJEK sa statusom PAUSED (sigurnosno pravilo, ne troši novac).

    Args:
        account_id: Ad account ID (sa ili bez 'act_' prefiksa).
        adset_id: ID adseta u koji oglas ide.
        name: Naziv oglasa.
        creative_id: ID postojećeg creative-a (iz create_ad_creative).
    """
    return await _graph("POST", f"{_act(account_id)}/ads", {
        "name": name,
        "adset_id": adset_id,
        "status": "PAUSED",  # sigurnosno pravilo — uvijek PAUSED
        "creative": _jsonify({"creative_id": creative_id}),
    })


@mcp.tool()
async def duplicate_adset(
    adset_id: str,
    campaign_id: str | None = None,
    deep_copy: bool = True,
    new_name: str | None = None,
) -> dict[str, Any]:
    """Klonira postojeći adset — kopija UVIJEK nastaje kao PAUSED (sigurnosno pravilo).

    Args:
        adset_id: ID adseta koji se klonira.
        campaign_id: Opciono — ID kampanje u koju kopija ide (default: ista kampanja).
        deep_copy: Ako je True (default), kopiraju se i oglasi unutar adseta.
        new_name: Opcioni novi naziv kopije.
    """
    params: dict[str, Any] = {
        "status_option": "PAUSED",  # sigurnosno pravilo — kopija uvijek PAUSED
        "deep_copy": "true" if deep_copy else "false",
        "campaign_id": campaign_id,
    }
    if new_name:
        params["rename_options"] = _jsonify({
            "rename_strategy": "ONLY_TOP_LEVEL_RENAME",
            "rename_prefix": "",
            "rename_suffix": "",
        })
    result = await _graph("POST", f"{adset_id}/copies", params)
    # Graph API copies endpoint ne podržava direktno zadavanje imena,
    # pa kopiju preimenujemo naknadno ako je novo ime zadato.
    new_id = result.get("copied_adset_id") or result.get("ad_object_ids", [{}])[0].get("copied_id")
    if new_name and new_id:
        await _graph("POST", str(new_id), {"name": new_name})
        result["renamed_to"] = new_name
    return result


@mcp.tool()
async def upload_image(
    account_id: str,
    image_path: str | None = None,
    image_url: str | None = None,
) -> dict[str, Any]:
    """Uploaduje sliku u ad account i vraća image_hash za korištenje u creative-u.

    Args:
        account_id: Ad account ID (sa ili bez 'act_' prefiksa).
        image_path: Lokalna putanja do slike (JPG/PNG). Zadaj ovo ILI image_url.
        image_url: Javni URL slike — server je preuzme pa uploaduje.
    """
    if not image_path and not image_url:
        raise ValueError("Zadaj image_path ili image_url.")

    if image_url:
        async with httpx.AsyncClient(timeout=120.0, follow_redirects=True) as client:
            dl = await client.get(image_url)
            dl.raise_for_status()
            content = dl.content
            filename = image_url.split("/")[-1].split("?")[0] or "image.jpg"
    else:
        p = Path(image_path)
        if not p.is_file():
            raise ValueError(f"Fajl ne postoji: {image_path}")
        content = p.read_bytes()
        filename = p.name

    return await _graph(
        "POST",
        f"{_act(account_id)}/adimages",
        files={"filename": (filename, content)},
    )


@mcp.tool()
async def upload_video(
    account_id: str,
    video_path: str | None = None,
    video_url: str | None = None,
    title: str | None = None,
) -> dict[str, Any]:
    """Uploaduje video u ad account i vraća video_id za korištenje u creative-u.

    Args:
        account_id: Ad account ID (sa ili bez 'act_' prefiksa).
        video_path: Lokalna putanja do videa (MP4/MOV). Zadaj ovo ILI video_url.
        video_url: Javni URL videa — Meta ga preuzima direktno (file_url).
        title: Opcioni naziv videa.
    """
    if not video_path and not video_url:
        raise ValueError("Zadaj video_path ili video_url.")

    if video_url:
        return await _graph("POST", f"{_act(account_id)}/advideos", {
            "file_url": video_url,
            "title": title,
        })

    p = Path(video_path)
    if not p.is_file():
        raise ValueError(f"Fajl ne postoji: {video_path}")
    return await _graph(
        "POST",
        f"{_act(account_id)}/advideos",
        params={"title": title} if title else {},
        files={"source": (p.name, p.read_bytes())},
    )


# ---------------------------------------------------------------------------
# Izmjene
# ---------------------------------------------------------------------------

@mcp.tool()
async def update_adset(
    adset_id: str,
    name: str | None = None,
    targeting: dict[str, Any] | None = None,
    optimization_goal: str | None = None,
    bid_strategy: str | None = None,
    bid_amount: int | None = None,
    start_time: str | None = None,
    end_time: str | None = None,
    promoted_object: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Mijenja postojeći adset (naziv, targeting, cilj optimizacije, bid, termine).

    Ovaj alat NAMJERNO ne mijenja status — za pauziranje/aktivaciju koristi update_status.
    Za budžet koristi update_budget.

    Args:
        adset_id: ID adseta.
        name: Novi naziv. Opciono.
        targeting: Novi kompletan targeting spec (zamjenjuje postojeći u cijelosti).
        optimization_goal: Novi cilj optimizacije, npr. "OFFSITE_CONVERSIONS".
        bid_strategy: Npr. "LOWEST_COST_WITHOUT_CAP", "COST_CAP".
        bid_amount: Bid/cost cap u najmanjim jedinicama valute.
        start_time: ISO 8601 vrijeme početka.
        end_time: ISO 8601 vrijeme kraja.
        promoted_object: Npr. {"pixel_id": "...", "custom_event_type": "PURCHASE"}.
    """
    params = {
        "name": name,
        "targeting": _jsonify(targeting),
        "optimization_goal": optimization_goal,
        "bid_strategy": bid_strategy,
        "bid_amount": bid_amount,
        "start_time": start_time,
        "end_time": end_time,
        "promoted_object": _jsonify(promoted_object),
    }
    if all(v is None for v in params.values()):
        raise ValueError("Zadaj bar jedno polje za izmjenu.")
    return await _graph("POST", adset_id, params)


@mcp.tool()
async def update_budget(
    object_id: str,
    daily_budget: int | None = None,
    lifetime_budget: int | None = None,
) -> dict[str, Any]:
    """Mijenja budžet kampanje ili adseta.

    Args:
        object_id: ID kampanje (CBO) ili adseta.
        daily_budget: Novi dnevni budžet u najmanjim jedinicama valute (1000 = 10.00 EUR).
        lifetime_budget: Novi ukupni budžet u najmanjim jedinicama valute.
    """
    if daily_budget is None and lifetime_budget is None:
        raise ValueError("Zadaj daily_budget ili lifetime_budget.")
    return await _graph("POST", object_id, {
        "daily_budget": daily_budget,
        "lifetime_budget": lifetime_budget,
    })


@mcp.tool()
async def update_status(
    object_id: str,
    status: str,
    confirm: bool = False,
) -> dict[str, Any]:
    """Mijenja status kampanje, adseta ili oglasa: PAUSED, ACTIVE ili ARCHIVED.

    ⚠️ SIGURNOSNO PRAVILO: Ovo je JEDINI alat koji smije aktivirati objekt (ACTIVE)
    i time pokrenuti trošenje novca. Prije SVAKOG poziva sa status="ACTIVE" moraš
    korisniku eksplicitno reći koji objekt aktiviraš (naziv + ID + budžet) i dobiti
    njegovu izričitu potvrdu u razgovoru — tek onda pozovi alat sa confirm=True.
    NIKAD ne postavljaj confirm=True bez prethodne potvrde korisnika u toj poruci.

    Args:
        object_id: ID kampanje, adseta ili oglasa.
        status: "PAUSED", "ACTIVE" ili "ARCHIVED".
        confirm: Mora biti True za status="ACTIVE" — postavlja se ISKLJUČIVO nakon
            što je korisnik eksplicitno potvrdio aktivaciju. Za PAUSED/ARCHIVED nije potreban.
    """
    status = status.upper()
    if status not in {"PAUSED", "ACTIVE", "ARCHIVED"}:
        raise ValueError('Status mora biti "PAUSED", "ACTIVE" ili "ARCHIVED".')

    if status == "ACTIVE" and not confirm:
        raise RuntimeError(
            "ODBIJENO: aktivacija zahtijeva eksplicitnu potvrdu korisnika. "
            "Reci korisniku koji objekt želiš aktivirati (naziv, ID, budžet) i "
            "sačekaj njegovu izričitu potvrdu, pa ponovo pozovi update_status "
            "sa confirm=True."
        )

    return await _graph("POST", object_id, {"status": status})


if __name__ == "__main__":
    mcp.run(transport="stdio")
