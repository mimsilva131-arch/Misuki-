#!/usr/bin/env python3
"""Opt-in Cloudflare DNS switch for a custom Misuki domain."""
import os, sys, requests
API="https://api.cloudflare.com/client/v4"
token=os.getenv("CLOUDFLARE_API_TOKEN","").strip()
zone_id=os.getenv("CLOUDFLARE_ZONE_ID","").strip()
record_id=os.getenv("CLOUDFLARE_DNS_RECORD_ID","").strip()
record_name=os.getenv("CLOUDFLARE_DNS_RECORD_NAME","").strip()
primary=os.getenv("MISUKI_PRIMARY_ORIGIN","").strip()
emergency=os.getenv("MISUKI_EMERGENCY_ORIGIN","").strip()
mode=sys.argv[1].strip().lower() if len(sys.argv)>1 else ""
if mode not in {"emergency","primary"}: raise SystemExit("Usage: cloudflare_failover.py emergency|primary")
if not all((token,zone_id,record_id,record_name,primary,emergency)): raise SystemExit("Missing Cloudflare failover configuration.")
target=emergency if mode=="emergency" else primary
r=requests.put(f"{API}/zones/{zone_id}/dns_records/{record_id}",
 headers={"Authorization":f"Bearer {token}","Content-Type":"application/json"},
 json={"type":os.getenv("CLOUDFLARE_DNS_RECORD_TYPE","CNAME"),"name":record_name,
       "content":target,"ttl":int(os.getenv("CLOUDFLARE_DNS_TTL","60")),
       "proxied":os.getenv("CLOUDFLARE_DNS_PROXIED","true").lower()=="true"},timeout=15)
r.raise_for_status()
p=r.json()
if not p.get("success"): raise SystemExit(f"Cloudflare rejected DNS failover: {p}")
print(f"Cloudflare DNS switched to {target} ({mode}).")
