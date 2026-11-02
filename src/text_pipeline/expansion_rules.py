"""Versioned eligibility, target and content-type rules for the expansion dataset.

RULES_VERSION = expansion-rules-1.0 (defined 2026-11-01 on 2023-2024 data
structure only; no market data used). Targets are assigned only when named:
  BTC  - bitcoin, btc, satoshi(s), sats-as-bitcoin units, lightning network
  ETH  - ethereum, ether, eth, vitalik? (no: a person is not the asset)
  DOGE_COIN - dogecoin, $doge
  NFT_COLLECTIBLES - nft(s), digital collectibles / trading cards
  other_crypto_asset - other named coins/tokens from a fixed list
  crypto_general - general crypto/digital-asset/blockchain/stablecoin/DeFi
NFTs and general crypto statements are never mapped to ETH.
"""
import re

RULES_VERSION = "expansion-rules-1.0"

T_BTC = re.compile(r"\bbitcoin(s|ers?)?\b|\bbtc\b|\$btc\b|\blightning network\b|\bsatoshis?\b", re.I)
T_ETH = re.compile(r"\bethereum\b|\bether\b|\beth\b|\$eth\b", re.I)
T_DOGE = re.compile(r"\bdogecoin\b|\$doge\b", re.I)
T_NFT = re.compile(r"\bnfts?\b|\bdigital (collectibles?|trading cards?)\b", re.I)
T_OTHER = re.compile(r"\b(solana|sol|xrp|ripple|cardano|ada|bnb|tether|usdt|usdc|litecoin|ltc|polkadot|avalanche|"
                     r"avax|chainlink|link|shiba inu|shib|pepe|tron|trx|toncoin|ton|polygon|matic|monero|xmr|"
                     r"stellar|xlm|cosmos|atom|arbitrum|optimism|aptos|sui|hbar|hedera|wlfi)\b", re.I)
T_GENERAL = re.compile(r"\bcrypto\w*\b|\bdigital assets?\b|\bvirtual currenc(y|ies)\b|\bblockchains?\b|"
                       r"\bstablecoins?\b|\bdefi\b|\bdecentrali[sz]ed finance\b|\btokeni[sz]\w+\b|\bweb3\b|"
                       r"\baltcoins?\b|\bmemecoins?\b|\bcbdcs?\b|\bcrypto[- ]assets?\b|\bspot (bitcoin|ether) etfs?\b",
                       re.I)
# Ambiguous ticker-like words only count with crypto context nearby.
AMBIG_OTHER = {"sol", "ada", "link", "ton", "atom", "sui", "ripple", "optimism", "polygon", "avalanche", "tron"}

PRICE_COMMENTARY = re.compile(
    r"\bprice (analysis|prediction|forecast|watch|action)\b|\btechnical analysis\b|\bchart\b|"
    r"\b(support|resistance)\b|\bbreak(s|ing)? (above|below|out)\b|\brall(y|ies)\b|\bsurges?\b|\bplunges?\b|"
    r"\bdips?\b|\btumbles?\b|\bsoars?\b|\bslides?\b|\bbull(s|ish)?\b|\bbear(s|ish)?\b|\bto the moon\b|"
    r"\b\d+(\.\d+)?%\b|\$\d[\d,.]*\s?(k|m|b)?\b", re.I)


def targets_for(text: str, scope_default=None):
    t = text or ""
    out = []
    if T_BTC.search(t):
        out.append("BTC")
    if T_ETH.search(t):
        out.append("ETH")
    if T_DOGE.search(t):
        out.append("DOGE_COIN")
    if T_NFT.search(t):
        out.append("NFT_COLLECTIBLES")
    others = {m.group(0).lower() for m in T_OTHER.finditer(t)}
    has_general = bool(T_GENERAL.search(t))
    if others - AMBIG_OTHER or (others & AMBIG_OTHER and (has_general or out)):
        out.append("other_crypto_asset")
    if has_general and not out:
        out.append("crypto_general")
    if not out and scope_default:
        out.append(scope_default)
    return out


def is_crypto(text: str) -> bool:
    return bool(targets_for(text))


def content_type(headline: str, categories=()):
    cats = {c.lower() for c in categories}
    if cats & {"company news", "press release", "press releases", "sponsored", "partner content"}:
        return "sponsored_or_press_release"
    if PRICE_COMMENTARY.search(headline or "") or cats & {"price analysis", "technical analysis"}:
        return "market_price_commentary"
    return "news_or_statement"
