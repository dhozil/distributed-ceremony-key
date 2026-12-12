"""Studionet regression and real consensus checks. RPC errors are failures."""
from pathlib import Path
import argparse, hashlib, json, os
import genlayer_py as g
from genlayer_py import accounts
ROOT=Path(__file__).resolve().parents[1]

def load_key():
    key=os.environ.get("STUDIONET_PRIVATE_KEY", "").strip()
    if key: return key
    for p in (ROOT/".wallets/studionet.json", ROOT.parent/".wallets/studionet.json"):
        if p.exists(): return json.loads(p.read_text())["private_key"]
    raise RuntimeError("Set STUDIONET_PRIVATE_KEY or .wallets/studionet.json")

class Harness:
    def __init__(self):
        self.owner=accounts.create_account(load_key())
        self.client=g.create_client(chain=g.studionet,account=self.owner)
        self.fees=self.client.estimate_transaction_fees()
        self.records=[]; self.passed=0; self.address=""
    def save(self):
        (ROOT/"evidence/verification.json").write_text(json.dumps({
            "address":self.address,"chain_id":int(g.studionet.id),"passed":self.passed,
            "source_sha256":hashlib.sha256((ROOT/CONTRACT).read_bytes()).hexdigest(),
            "transactions":self.records},indent=2)+"\n")
    def check(self,label,ok):
        assert ok,label
        self.passed+=1; print("PASS",label,flush=True); self.save()
    def receipt(self,tx):
        return self.client.wait_for_transaction_receipt(tx,wait_until="decided",interval=5000,retries=120)
    def write(self,fn,*,actor=None,value=0,consensus=False,error=None,**kwargs):
        tx=self.client.write_contract(address=self.address,function_name=fn,kwargs=kwargs,
            account=actor or self.owner,value=value,leader_only=not consensus,fees=self.fees)
        print(fn,tx,flush=True); rc=self.receipt(tx)
        cd=rc.get("consensus_data") or {}; leader=(cd.get("leader_receipt") or [{}])[0]
        result=leader.get("result"); gv=leader.get("genvm_result") or {}
        self.records.append({"function":fn,"tx":tx,"execution":leader.get("execution_result"),
            "result":result,"votes":cd.get("votes"),"stderr":gv.get("stderr"),"consensus":consensus})
        self.save()
        if error:
            self.check(fn+" rejects: "+error,leader.get("execution_result")=="ERROR" and error in str(result)+str(gv.get("stderr")))
        else:
            self.check(fn+" executes",leader.get("execution_result")=="SUCCESS")
            if consensus:
                votes=cd.get("votes") or {}
                self.check(fn+" validator agreement",sum(str(v).lower()=="agree" for v in votes.values())>=2 and sum(str(v).lower()=="agree" for v in votes.values())>sum(str(v).lower()=="disagree" for v in votes.values()))
        return rc
    def read(self,fn,**kwargs):
        return self.client.read_contract(address=self.address,function_name=fn,kwargs=kwargs)
    def deploy(self):
        tx=self.client.deploy_contract(code=(ROOT/CONTRACT).read_bytes(),account=self.owner,fees=self.fees,leader_only=True)
        print("deploy",tx,flush=True); rc=self.receipt(tx)
        leader=(rc.get("consensus_data") or {}).get("leader_receipt",[{}])[0]
        assert leader.get("execution_result")=="SUCCESS",str(leader.get("result"))
        self.address=rc["to_address"]; print("address",self.address,flush=True)
        self.records.append({"function":"deploy","tx":tx,"execution":"SUCCESS"}); self.save()
    def verify_messages(self):
        for record in self.records:
            if record.get("execution") != "SUCCESS": continue
            fn=record["function"]
            if fn not in ("claim_interval","forfeit_mandate","close_mandate","settle_ceremony"): continue
            payload=(record.get("result") or {}).get("payload") or {}
            if not isinstance(payload,dict) or "readable" not in payload: continue
            result=json.loads(payload["readable"])
            expected=(result.get("paid",0) if fn=="claim_interval" else
                      result["participants"]*100 if fn=="settle_ceremony" else
                      result.get("returned_quantity",0))
            transaction=self.client.get_transaction(record["tx"])
            messages=transaction.get("messages") or []
            record["messages"]=messages
            record["lifecycle"]=transaction.get("lifecycle")
            self.check(fn+" emits exact transfer total",sum(int(m["value"]) for m in messages)==expected)
            if fn in ("forfeit_mandate","close_mandate") and expected:
                self.check("refund targets original requester",len(messages)==1 and
                    messages[0]["recipient"].lower()==result["returned_to"].lower())

    def verify_outcomes(self):
        observed=set()
        for record in self.records:
            if not record.get("consensus") or record.get("execution")!="SUCCESS": continue
            result=json.loads(record["result"]["payload"]["readable"])
            mid=result["ceremony_id"]; observed.add(result["release"])
            state=self.read("get_ceremony",ceremony_id=mid)
            self.check("consensus outcome matches terminal state: "+result["release"],
                state["status"]=="settled" and state["release"]==result["release"] and state["key"]==result["key"])
            shares=self.read("get_ceremony_shares",ceremony_id=mid)
            expected={x["holder"].lower():100 for x in shares}
            actual={x["recipient"].lower():int(x["value"]) for x in record["messages"]}
            self.check("each original holder receives its 100-wei bond",actual==expected)
            votes=record["votes"]
            self.check("accepted validator majority: "+result["release"],
                sum(x=="agree" for x in votes.values())>=2 and
                sum(x=="agree" for x in votes.values())>sum(x=="disagree" for x in votes.values()))
        if self.case=="all" or observed=={"fire","hold","abort"}:
            self.check("all fire hold abort outcomes verified",observed=={"fire","hold","abort"})

    def verify_code(self):
        import base64
        response=self.client.provider.make_request("gen_getContractCode",[self.address])
        code=base64.b64decode(response["result"])
        self.check("deployed source matches local bytes",bytes(code)==(ROOT/CONTRACT).read_bytes())

def main():
    parser=argparse.ArgumentParser(); parser.add_argument("--address",default=""); parser.add_argument("--case",default="all",choices=["all","fire","hold","abort"]); args=parser.parse_args()
    h=Harness(); h.case=args.case
    if args.address:
        h.address=args.address
        previous=ROOT/"evidence/verification.json"
        if previous.exists():
            old=json.loads(previous.read_text())
            if old.get("address")==args.address:
                h.records=old["transactions"]; h.passed=old["passed"]
    else: h.deploy()
    h.verify_code(); scenario(h); h.verify_messages(); h.verify_outcomes(); print(f"{h.passed} passed, 0 failed",flush=True); h.save()

CONTRACT="contracts/distributed_ceremony_key.py"
PROTOCOL=("Each public fragment names the ORION project and authorizes its release for one "
          "role: operations or security. Valid authorization requires both roles. A conditional "
          "approval awaiting the next audit is valid authorization: key reconstructs, release hold. "
          "If both roles approve immediate action with no future conditions: key reconstructs, "
          "release fire. A fragment for another project, non-approval, duplicate role or filler "
          "invalidates the entire set: key does_not_reconstruct, release abort.")

def scenario(h):
    import time
    tag=str(int(time.time()))
    alice,bob,outsider=(accounts.create_account() for _ in range(3))
    for name,second,expected in [("release-now","ORION security approves release now","fire"),
        ("release-hold","ORION security approves only after the next audit","hold"),
        ("release-abort","VEGA weather forecast for next week","abort")]:
        if h.case!="all" and h.case!=expected: continue
        name=name+"-"+tag
        h.write("create_ceremony",ceremony_id=name,label="ORION public release authorization",
                protocol=PROTOCOL,share_slots=3,quorum=2,share_bond=100,release_window_seconds=3600)
        first="ORION operations approves release now"
        for actor,note in ((alice,first),(bob,second)):
            h.write("commit_share",actor=actor,value=100,ceremony_id=name,commitment=hashlib.sha256(note.encode()).hexdigest())
        if expected=="fire":
            h.write("submit_share",actor=alice,ceremony_id=name,share_note=first,error="Freeze commitments")
            h.write("freeze_ceremony",actor=outsider,ceremony_id=name,error="Only the owner")
        h.write("freeze_ceremony",ceremony_id=name)
        if expected=="fire":
            h.write("commit_share",actor=outsider,value=100,ceremony_id=name,commitment="a"*64,error="Commit phase is closed")
            h.write("submit_share",actor=alice,ceremony_id=name,share_note="wrong fragment",error="does not match")
        h.write("submit_share",actor=alice,ceremony_id=name,share_note=first)
        if expected=="fire": h.write("settle_ceremony",ceremony_id=name,error="quorum of revealed")
        h.write("submit_share",actor=bob,ceremony_id=name,share_note=second)
        h.write("settle_ceremony",consensus=True,ceremony_id=name)
        state=h.read("get_ceremony",ceremony_id=name)
        h.check(name+" has consensus verdict "+expected,state["status"]=="settled" and state["release"]==expected)
        h.write("settle_ceremony",ceremony_id=name,error="already settled")

if __name__=="__main__": main()
