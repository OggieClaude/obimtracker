# Meta Ads MCP Server

MCP server (Python, FastMCP, stdio) za upravljanje Meta oglasima kroz Claude,
preko Meta Graph API-ja (default `v23.0`).

## Sigurnosno pravilo

- **Svaki objekt koji se kreira (kampanja, adset, oglas, duplikat) nastaje sa
  statusom `PAUSED`.** Nikad `ACTIVE` po defaultu — hardkodirano u serveru.
- **Jedini alat koji smije aktivirati objekt je `update_status`** — i on odbija
  `status="ACTIVE"` bez `confirm=True`, a opis alata nalaže Claudeu da prije
  svakog aktiviranja zatraži tvoju izričitu potvrdu u razgovoru.

## Instalacija

```bash
cd meta-ads-mcp
python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env               # pa upiši META_ACCESS_TOKEN u .env
```

## Test tokena

```bash
python test_connection.py
```

ili direktno curl-om:

```bash
curl "https://graph.facebook.com/v23.0/me/adaccounts?fields=name,account_id&access_token=MOJ_TOKEN"
```

Očekivani rezultat: JSON lista tvojih ad accounta.

## Spajanje na Claude

### Claude Code (CLI)

```bash
claude mcp add meta-ads -- /puna/putanja/do/meta-ads-mcp/.venv/bin/python /puna/putanja/do/meta-ads-mcp/server.py
```

### Claude Desktop

U `claude_desktop_config.json` dodaj:

```json
{
  "mcpServers": {
    "meta-ads": {
      "command": "/puna/putanja/do/meta-ads-mcp/.venv/bin/python",
      "args": ["/puna/putanja/do/meta-ads-mcp/server.py"]
    }
  }
}
```

Token se čita iz `.env` fajla pored `server.py` — ne treba ga stavljati u config.

## Alati

**Čitanje:** `list_ad_accounts`, `list_campaigns`, `list_adsets`, `list_ads`,
`get_insights` (spend, CPM, CPC, CTR, ROAS...), `get_campaign`, `get_adset`,
`get_ad`, `get_creative`

**Kreiranje (uvijek PAUSED):** `create_campaign`, `create_adset`,
`create_ad_creative`, `create_ad`, `duplicate_adset`, `upload_image`, `upload_video`

**Izmjene:** `update_adset` (targeting, naziv, cilj), `update_budget`,
`update_status` (PAUSED / ACTIVE / ARCHIVED — ACTIVE traži potvrdu)

## Napomene

- Budžeti se zadaju u **najmanjim jedinicama valute**: `1000` = 10.00 EUR/USD.
- `account_id` može sa ili bez `act_` prefiksa — server normalizuje.
- Greške Graph API-ja se vraćaju čitljivo (poruka + error code).
