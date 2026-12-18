"""Public digital asset market snapshot. No account data."""
import datetime as dt
import json
import math
import os
from pathlib import Path
import time
from urllib.request import Request, urlopen
from urllib.parse import urlencode
from urllib.error import HTTPError

# Broad, public market research universe. IDs are never wallet identifiers.
IDS = sorted(set("""
bitcoin ethereum solana ripple cardano avalanche-2 binancecoin dogecoin
tether usd-coin dai true-usd first-digital-usd ethena-usde wrapped-bitcoin
staked-ether wrapped-steth rocket-pool-eth chainlink aave uniswap compound-governance-token
maker sky curve-dao-token convex-finance balancer 1inch pancakeswap-token
lido-dao jupiter-exchange-solana raydium orca marinade-finance jito-governance-token
zcash monero dash decred verge ravencoin bitcoin-cash bitcoin-gold litecoin
ethereum-classic kaspa ergo dogwifcoin bonk pepe floki shiba-inu mog-coin
based-brett turbo dog-go-to-the-moon-runes dogs degen-base
duko milady-meme-coin bob bob-token sundog samoyedcoin cat-in-a-dogs-world
popcat goatseus-maximus fartcoin spx6900 pudgy-penguins notcoin
the-open-network hamster-kombat catizen sui aptos near the-graph
internet-computer filecoin arweave chia bittorrent helium theta-token
akash-network render-token render-network fetch-ai singularitynet bittensor
ocean-protocol worldcoin-wld io-net grass virtual-protocol ai16z
algorand cosmos osmosis injective-protocol sei-network celestia
akash-network polkadot kusama moonbeam astar rmrk
tron stellar hedera-hashgraph vechain eos tezos neo gas iota
mina-protocol harmony flow stacks blockstack fantom sonic-3
multiversx elrond-erd kava oasis-network zilliqa waves qtum
arbitrum optimism matic-network polygon-ecosystem-token starknet
scroll zksync zkspace immutable-x loopring metis-token manta-network
celo ethereum-name-service
axie-infinity smooth-love-potion the-sandbox decentraland gala
vulcan-forged gods-unchained enjincoin illuvium yield-guild-games beam-2
apex-token-2 apex-pro dar-open-network dymension hashflow pyth-network band-protocol
dia tellor api3 uma livepeer siacoin storj audius
ondo-finance pendle ethena yearn-finance synthetix-network-token
dydx dydx-chain gmx hyperliquid drift-protocol aevo
wormhole layerzero axelar thorchain renzo eigenlayer
crypto-com-chain okb kucoin-shares gatechain-token voyager-token trust-wallet-token
terra-luna terra-luna-2 terrausd vega-protocol seedify-fund
cetus-protocol navi-protocol scallop-2 suilend deepbook
project-galaxy galxe gravity stormx holo nervos-network
""".split()))
CG = "https://api.coingecko.com/api/v3/"
PAP = "https://api.coinpaprika.com/v1/tickers"

def fetch(url, anonymous=False):
    headers = {"User-Agent": "public-market-monitor/1.0"}
    key = os.getenv("COINGECKO_DEMO_API_KEY", "").strip()
    if key and not anonymous and url.startswith(CG):
        headers["x-cg-demo-api-key"] = key
    for attempt in range(3):
        try:
            with urlopen(Request(url, headers=headers), timeout=25) as f:
                return json.load(f)
        except Exception as exc:
            if attempt == 2 or isinstance(exc, HTTPError) and exc.code in (400,401,403,404):
                raise
            time.sleep(5 * (attempt+1))

def number(x):
    return type(x) in (float,int) and math.isfinite(x)

def quote(row, now, backup=False):
    if not backup and row["id"] == "based-brett":
        if row["symbol"].upper() != "BRETT" or row["name"].strip().lower() != "brett":
            raise ValueError("BRETT identity mismatch")
    data = row["quotes"]["USD"] if backup else row
    price = data.get("price" if backup else "current_price")
    stamp = row["last_updated"]
    age = now - dt.datetime.fromisoformat(stamp.replace("Z","+00:00")).timestamp()
    if not number(price) or price <= 0 or not -60 <= age <= 5400:
        raise ValueError("invalid or stale")
    out = dict(symbol=row["symbol"].upper(),name=row["name"],usd=price,updated=stamp,
               source="CoinPaprika" if backup else "CoinGecko",id=row["id"])
    for period in ("24h","7d","14d","30d"):
        out[period] = data.get("percent_change_"+period if backup else
                               "price_change_percentage_"+period+"_in_currency")
    out.update(cap=data.get("market_cap"),volume=data.get("volume_24h" if backup else "total_volume"),
               ath_pct=data.get("percent_from_price_ath" if backup else "ath_change_percentage"))
    return {k:v if k in ("id","name","symbol","updated","source") or number(v) else None
            for k,v in out.items()}

def collect(get=fetch):
    errors, quotes, backup = [], {}, {}
    auth = "untested" if get is fetch and os.getenv("COINGECKO_DEMO_API_KEY","").strip() else "unconfigured"
    def request(label,url,kind):
        nonlocal auth
        try:
            if get is fetch and url.startswith(CG) and auth != "unconfigured":
                if auth == "rejected":
                    payload = fetch(url, anonymous=True)
                else:
                    try:
                        payload = get(url)
                        auth = "accepted"
                    except HTTPError as exc:
                        if exc.code != 401:
                            raise
                        auth = "rejected"
                        detail = ""
                        try:
                            code = json.loads(exc.read(4096))["status"]["error_code"]
                            if type(code) is int:
                                detail = f" code {code}"
                        except (TypeError, KeyError, ValueError, OSError):
                            pass
                        errors.append("CoinGecko HTTP 401"+detail+"; trying public feed")
                        payload = fetch(url, anonymous=True)
            else:
                payload = get(url)
            if not isinstance(payload,kind) or not payload:
                raise ValueError()
            return payload
        except Exception as exc:
            errors.append(f"{label}: {type(exc).__name__} {getattr(exc,'code','')}")
            return kind()
    for pos in range(0,len(IDS),100):
        args = dict(vs_currency="usd",ids=",".join(IDS[pos:pos+100]),per_page=100,
                    price_change_percentage="24h,7d,14d,30d",sparkline="false")
        for row in request(f"markets {pos}",CG+"coins/markets?"+urlencode(args),list):
            try:
                if row["id"] in IDS:
                    quotes[row["id"]] = quote(row,time.time())
            except (KeyError,ValueError,TypeError,AttributeError):
                continue
    global_data = request("global",CG+"global",dict).get("data") or {}
    dom = (global_data.get("market_cap_percentage") or {}).get("btc")
    stamp = global_data.get("updated_at")
    if not (number(dom) and 0 < dom < 100 and number(stamp) and -60 <= time.time()-stamp <= 5400):
        errors.append("dominance missing or stale")
        dom = None
    missing = sorted(set(IDS)-quotes.keys())
    if missing:
        for row in request("backup",PAP,list):
            try:
                q = quote(row,time.time(),True)
                backup[q["id"]] = q
            except (KeyError,ValueError,TypeError,AttributeError):
                continue
    # Keep namespaces separate. Never infer identity from ticker collisions.
    for q in quotes.values():
        for base in ("bitcoin","ethereum"):
            for period in ("7d","14d","30d"):
                a,b=q[period],quotes.get(base,{}).get(period)
                if number(a) and number(b) and b > -100:
                    q[base+"_"+period]=round(100*((100+a)/(100+b)-1),5)
    health = dict(demo_auth=auth, collected_at=dt.datetime.now(dt.timezone.utc).isoformat(),
                  expected=len(IDS),fresh=len(quotes),missing=missing,errors=errors,
                  backup_count=len(backup),btc_dominance_pct=dom,dominance_epoch=stamp,
                  demo_key_configured=bool(os.getenv("COINGECKO_DEMO_API_KEY","").strip()),
                  status="failed" if not quotes and not backup else "partial" if missing or errors else "ok")
    return health,quotes,backup

def save(result,root=Path("data")):
    h,q,b=result
    def write(path,val):
        file=root/path
        file.parent.mkdir(parents=True,exist_ok=True)
        file.write_text(json.dumps(val,sort_keys=True,allow_nan=False,separators=(",",":"))+"\n")
    write("crypto_health.json",h)
    write("crypto_latest.json",dict(h,quotes=q))
    write("crypto_backup.json",dict(collected_at=h["collected_at"],quotes=b))
    # First usable UTC snapshot. Never replace history on intraday reruns.
    path="crypto_daily/"+h["collected_at"][:10]+".json"
    if "bitcoin" in q and "ethereum" in q and not (root/path).exists():
        write(path,dict(h,quotes=q))
    print(json.dumps(h))
    return h["status"]=="failed" or not {"bitcoin","ethereum"} <= q.keys()

if __name__=="__main__":
    raise SystemExit(int(save(collect())))
