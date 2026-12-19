import hmac
import hashlib
import json
from fastapi import status
import config
import models


def _post_meta_webhook(client, payload):
    raw_body = json.dumps(payload).encode("utf-8")
    secret = config.META_APP_SECRET.encode("utf-8") if config.META_APP_SECRET else b"test-meta-app-secret"
    sig = "sha256=" + hmac.new(secret, raw_body, hashlib.sha256).hexdigest()
    return client.post(
        "/api/webhooks/whatsapp",
        content=raw_body,
        headers={
            "Content-Type": "application/json",
            "X-Hub-Signature-256": sig,
        },
    )


def test_smb_message_echoes_and_dedup(client, db, monkeypatch):
    monkeypatch.setattr(config, "SUPPORT_WHATSAPP_PHONE", "+918780001820")
    monkeypatch.setattr(config, "SUPPORT_WHATSAPP_PHONE_NUMBER_ID", "1537463196107195")
    echo_id = "wamid.COEXIST_ECHO_001"
    payload = {
        "entry": [
            {
                "changes": [
                    {
                        "field": "smb_message_echoes",
                        "value": {
                            "metadata": {
                                "display_phone_number": "918780001820",
                                "phone_number_id": "1537463196107195",
                            },
                            "message_echoes": [
                                {
                                    "id": echo_id,
                                    "from": "918780001820",
                                    "to": "919876543211",
                                    "timestamp": "1733900000",
                                    "type": "text",
                                    "text": {"body": "Replied from WhatsApp Business mobile app"},
                                }
                            ],
                        },
                    }
                ]
            }
        ]
    }

    res1 = _post_meta_webhook(client, payload)
    assert res1.status_code == status.HTTP_200_OK

    msgs = db.query(models.ChatMessage).filter(models.ChatMessage.meta_message_id == echo_id).all()
    assert len(msgs) == 1
    assert msgs[0].sender_type == "AGENT"
    assert msgs[0].customer_phone == "+919876543211"
    assert msgs[0].channel == "support"
    assert msgs[0].text == "Replied from WhatsApp Business mobile app"
    assert msgs[0].is_read is True

    # Replay must not create duplicates
    res2 = _post_meta_webhook(client, payload)
    assert res2.status_code == status.HTTP_200_OK
    assert db.query(models.ChatMessage).filter(models.ChatMessage.meta_message_id == echo_id).count() == 1


def test_coexistence_history_and_state_sync(client, db, monkeypatch):
    monkeypatch.setattr(config, "SUPPORT_WHATSAPP_PHONE", "+918780001820")
    monkeypatch.setattr(config, "SUPPORT_WHATSAPP_PHONE_NUMBER_ID", "1537463196107195")
    hist_out_id = "wamid.HIST_OUT_001"
    hist_in_id = "wamid.HIST_IN_002"
    payload = {
        "entry": [
            {
                "changes": [
                    {
                        "field": "history",
                        "value": {
                            "metadata": {
                                "display_phone_number": "918780001820",
                                "phone_number_id": "1537463196107195",
                            },
                            "history": [
                                {
                                    "threads": [
                                        {
                                            "id": "919876543212",
                                            "messages": [
                                                {
                                                    "id": hist_in_id,
                                                    "from": "919876543212",
                                                    "timestamp": "1733899000",
                                                    "type": "text",
                                                    "text": {"body": "Old customer message"},
                                                    "history_context": {"status": "READ"},
                                                },
                                                {
                                                    "id": hist_out_id,
                                                    "from": "918780001820",
                                                    "to": "919876543212",
                                                    "timestamp": "1733899100",
                                                    "type": "text",
                                                    "text": {"body": "Old agent reply"},
                                                    "history_context": {"status": "DELIVERED"},
                                                },
                                            ],
                                        }
                                    ]
                                }
                            ],
                        },
                    },
                    {
                        "field": "smb_app_state_sync",
                        "value": {
                            "state_sync": [
                                {
                                    "type": "contact",
                                    "action": "add",
                                    "contact": {
                                        "full_name": "Aarav Patel",
                                        "phone_number": "919876543212",
                                    },
                                }
                            ]
                        },
                    },
                ]
            }
        ]
    }

    res = _post_meta_webhook(client, payload)
    assert res.status_code == status.HTTP_200_OK

    in_msg = db.query(models.ChatMessage).filter(models.ChatMessage.meta_message_id == hist_in_id).first()
    out_msg = db.query(models.ChatMessage).filter(models.ChatMessage.meta_message_id == hist_out_id).first()
    assert in_msg is not None and in_msg.sender_type == "CUSTOMER" and in_msg.is_read is True
    assert out_msg is not None and out_msg.sender_type == "AGENT" and out_msg.is_read is True

    contact = db.query(models.Contact).filter(models.Contact.phone == "+919876543212").first()
    assert contact is not None
    assert contact.name == "Aarav Patel"


def test_embedded_signup_settings_and_token_exchange(client, db, auth_headers, monkeypatch):
    monkeypatch.setattr(config, "META_APP_ID", "1128037383522327")
    monkeypatch.setattr(config, "META_EMBEDDED_SIGNUP_CONFIG_ID", "2118360062198977")
    monkeypatch.setattr(config, "META_APP_SECRET", "test_meta_app_secret_1234")

    class _FakeResp:
        def __init__(self, status_code, data):
            self.status_code = status_code
            self._data = data
            self.text = json.dumps(data)

        def json(self):
            return self._data

    def _fake_get(url, **kwargs):
        if "/oauth/access_token" in url:
            return _FakeResp(200, {"access_token": "EAA_FAKE_COEXISTENCE_TOKEN"})
        return _FakeResp(200, {"display_phone_number": "+91 87800 01820", "verified_name": "JWL Billion"})

    def _fake_post(url, **kwargs):
        return _FakeResp(200, {"success": True})

    import routers.settings as settings_router
    monkeypatch.setattr(settings_router.httpx, "get", _fake_get)
    monkeypatch.setattr(settings_router.httpx, "post", _fake_post)

    res_status = client.get("/api/settings/whatsapp/coexistence", headers=auth_headers)
    assert res_status.status_code == status.HTTP_200_OK
    assert res_status.json()["config_id"] == "2118360062198977"

    res_post = client.post(
        "/api/settings/whatsapp/embedded-signup",
        headers=auth_headers,
        json={
            "code": "fake_oauth_code",
            "waba_id": "1163131252775733",
            "phone_number_id": "1537463196107195",
        },
    )
    assert res_post.status_code == status.HTTP_200_OK
    body = res_post.json()
    assert body["subscribed"] is True
    assert body["display_phone_number"] == "+91 87800 01820"

    # Verify token was stored encrypted in IntegrationSecret, not plaintext in SystemSetting
    sec = db.query(models.IntegrationSecret).filter(
        models.IntegrationSecret.secret_reference == "meta_coexistence_access_token"
    ).first()
    assert sec is not None
    assert "EAA_FAKE_COEXISTENCE_TOKEN" not in sec.encrypted_value

    res_after = client.get("/api/settings/whatsapp/coexistence", headers=auth_headers)
    assert res_after.status_code == status.HTTP_200_OK
    assert res_after.json()["connected"] is True
    assert res_after.json()["waba_id"] == "1163131252775733"
