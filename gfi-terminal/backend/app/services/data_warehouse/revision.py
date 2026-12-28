"""Interactive, single-use authorization for one reviewed revision transaction."""
import base64
import getpass

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
import hashlib
import json
import re
import sys
from datetime import datetime, timedelta, timezone
from uuid import uuid4


def check_id(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9]{2,}(?:[-_.][A-Za-z0-9]+)*", value) or len(value) > 100:
        raise ValueError("Explicit review reference required")


def manifest(db, job, *, display=False):
    rows = db.execute("""
        SELECT thscode, day_ms, fields, sha256(old_record), sha256(incoming_record),
               old_record, incoming_record
        FROM import_conflicts WHERE import_id=? AND decision='replaced'
        ORDER BY thscode,day_ms
    """, [job])
    result = hashlib.sha256()
    count = 0
    while page := rows.fetchmany(256):
        for code, day, fields, old, new, before, after in page:
            result.update(json.dumps([code, day, fields, old, new], separators=(",", ":")).encode())
            count += 1
            if display:
                print(code, day, fields, before, "=>", after)
    if not count:
        raise ValueError("No revision to authorize")
    return result.hexdigest()


def confirm(summary):
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        raise ValueError("Review requires an interactive terminal")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    reason = input("修订原因 > ").strip()
    expected = "APPROVE " + hashlib.sha256(json.dumps(summary, sort_keys=True).encode()).hexdigest()
    if not any(c.isalnum() for c in reason) or input(f"确认以上全部差异，请完整输入 {expected} > ") != expected:
        raise ValueError("Revision not confirmed")
    return reason


# Provision only in the publisher's read-only installation. No defaults or
# keys from the candidate, request, environment, or importer's working directory.
APPROVERS = {}


def signature_for(message):
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        raise ValueError("Independent approval required")
    print(message.decode("utf8"))
    return input("独立审批签名（base64） > ").strip()


def payload(job, approval, source, baseline, digest, reason, signer, issued, expires, use_id):
    return json.dumps(dict(domain="GFI.revision.v1", import_id=job, approval_id=approval,
                           source_file_sha256=source, target_database_sha256=baseline,
                           conflict_manifest_sha256=digest, reason=reason, approver=signer,
                           authorized_us=issued, expires_us=expires, use_id=use_id),
                      ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()


def validate_signature(signer, signature, message):
    key = APPROVERS.get(signer)
    if not key or signer.casefold() == getpass.getuser().casefold():
        raise ValueError("Independent trusted signer required")
    try:
        Ed25519PublicKey.from_public_bytes(key).verify(base64.b64decode(signature, validate=True), message)
    except (InvalidSignature, ValueError, TypeError) as exc:
        raise ValueError("Invalid approval signature") from exc


def authorize(db, job, approval, source, baseline):
    check_id(approval)
    if db.execute("SELECT 1 FROM revision_approvals WHERE approval_id=?", [approval]).fetchone():
        raise ValueError("Approval already consumed")
    digest = manifest(db, job, display=sys.stdout.isatty())
    use_id = uuid4().hex
    issued = datetime.now(timezone.utc).replace(microsecond=0)
    expires = issued + timedelta(minutes=10)
    reason = confirm(dict(approval_id=approval, source_file_sha256=source,
                          target_database_sha256=baseline, conflict_manifest_sha256=digest,
                          use_id=use_id, expires_at=expires.isoformat()))
    if len(APPROVERS) != 1:
        raise ValueError("No unique approval trust anchor")
    signer = next(iter(APPROVERS))
    message = payload(job, approval, source, baseline, digest, reason, signer,
                      int(issued.timestamp())*1000000, int(expires.timestamp())*1000000, use_id)
    signature = signature_for(message)
    validate_signature(signer, signature, message)
    now = datetime.now(timezone.utc)
    if now >= expires:
        raise ValueError("Approval expired")
    db.execute("INSERT INTO revision_approvals VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
               [approval, job, source, baseline, digest, reason, signer, issued, expires, use_id, now, signature])


def verify(db, job, source, baseline):
    row = db.execute("""
        SELECT a.approval_id,a.conflict_manifest_sha256,reason,operator_name,
               epoch_us(authorized_at),epoch_us(expires_at),use_id,signature
        FROM revision_approvals a JOIN import_jobs j USING(import_id)
        WHERE a.import_id=? AND a.source_file_sha256=? AND a.target_database_sha256=?
          AND j.approval=a.approval_id AND j.policy='explicit_replace'
          AND j.source_file_hash=a.source_file_sha256 AND a.used_at>=a.authorized_at
          AND a.used_at<a.expires_at AND length(trim(reason))>0 AND length(trim(operator_name))>0
    """, [job, source, baseline]).fetchone()
    if not row or row[1] != manifest(db, job):
        raise ValueError("Unverified revision")
    approval, digest, reason, signer, start, end, use_id, signature = row
    check_id(approval)
    if not start <= datetime.now(timezone.utc).timestamp()*1000000 < end or end-start > 600000000:
        raise ValueError("Expired revision")
    validate_signature(signer, signature, payload(job, approval, source, baseline, digest, reason,
                                                   signer, start, end, use_id))
    return use_id
