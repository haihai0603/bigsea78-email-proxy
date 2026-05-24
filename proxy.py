"""
BigSea78 Email Proxy - 部署在 Render 上
Railway 无法访问阿里云 DNS，通过此代理中转邮件请求
"""
from flask import Flask, request, jsonify
from urllib.parse import quote, urlencode
import urllib.request
import hmac
from hashlib import sha1
import base64
import os
import uuid
from datetime import datetime

app = Flask(__name__)

# 阿里云 DirectMail 凭据（必须从环境变量读取，不可硬编码）
AK_ID = os.environ.get("ALIYUN_AK_ID", "")
AK_SECRET = os.environ.get("ALIYUN_AK_SECRET", "")
if not AK_ID or not AK_SECRET:
    raise RuntimeError("缺少环境变量: ALIYUN_AK_ID / ALIYUN_AK_SECRET")


def pct_encode(s):
    s = str(s)
    res = quote(s, safe="-_.~")
    res = res.replace("+", "%20").replace("*", "%2A").replace("%7E", "~")
    return res


def _sign_and_send(to_email: str, subject: str, body: str):
    """使用阿里云 DirectMail API 发送邮件"""
    params = {
        "Action": "SingleSendMail",
        "AccountName": "noreply@bigsea78.top",
        "FromAlias": "BigSea78",
        "AddressType": "1",
        "ReplyToAddress": "false",
        "ToAddress": to_email,
        "Subject": subject,
        "TextBody": body,
        "AccessKeyId": AK_ID,
        "Format": "JSON",
        "Version": "2017-06-22",
        "SignatureMethod": "HMAC-SHA1",
        "SignatureVersion": "1.0",
        "SignatureNonce": str(uuid.uuid4()),
        "Timestamp": datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ"),
        "RegionId": "cn-hangzhou",
    }

    sorted_items = sorted(params.items(), key=lambda x: x[0])
    canonical = "&".join(f"{pct_encode(k)}={pct_encode(v)}" for k, v in sorted_items)
    string_to_sign = f"GET&%2F&{pct_encode(canonical)}"
    key = (AK_SECRET + "&").encode("utf-8")
    sig = hmac.new(key, string_to_sign.encode("utf-8"), sha1).digest()
    params["Signature"] = base64.b64encode(sig).decode("utf-8")

    base_url = "https://dm.aliyuncs.com/"
    query = urlencode(params)
    url = f"{base_url}?{query}"

    for attempt in range(3):
        req = urllib.request.Request(url, headers={"Accept": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                result_bytes = resp.read()
                result = __import__("json").loads(result_bytes)
            if result.get("Code", "OK") != "OK":
                raise Exception(f"DirectMail API 错误: {result}")
            print(f"[PROXY] OK: {to_email}, EnvId={result.get('EnvId')}")
            return {"success": True, "data": result}
        except Exception as e:
            print(f"[PROXY] Attempt {attempt+1} failed: {e}")
            if attempt == 2:
                raise

    raise Exception("All attempts failed")


@app.route("/send", methods=["POST"])
def send():
    """Railway 调用此端点发送邮件"""
    try:
        data = request.get_json()
        if not data:
            return jsonify({"error": "No JSON body"}), 400

        to_email = data.get("to_email") or data.get("toAddress") or data.get("email")
        subject = data.get("subject") or data.get("Subject") or ""
        body = data.get("body") or data.get("TextBody") or data.get("text") or ""

        if not to_email:
            return jsonify({"error": "Missing to_email"}), 400

        result = _sign_and_send(to_email, subject, body)
        return jsonify({"success": True, "message": "邮件发送成功", **result})

    except Exception as e:
        print(f"[PROXY] Send failed: {e}")
        return jsonify({"success": False, "error": str(e)}), 500


@app.route("/health", methods=["GET"])
def health():
    return jsonify({"status": "ok", "service": "bigsea78-email-proxy"})


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port)
