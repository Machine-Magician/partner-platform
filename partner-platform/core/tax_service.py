import httpx
import logging
import re
from datetime import datetime
from core.config import settings

logger = logging.getLogger("platform")


class TaxService:
    """Интеграция с API ФНС через SOAP."""

    AUTH_URL = "https://openapi-test.gnivc.ru:8090/open-api/AuthService/0.1"
    API_URL = settings.TAX_API_URL
    MASTER_TOKEN = settings.TAX_MASTER_TOKEN
    _token: str = None

    async def _auth(self) -> str:
        """Получение временного токена."""
        if self._token:
            return self._token

        auth_xml = f"""<soapenv:Envelope xmlns:soapenv="http://schemas.xmlsoap.org/soap/envelope/" xmlns:ns="urn://x-artefacts-gnivc-ru/inplat/servin/OpenApiMessageConsumerService/types/1.0">
  <soapenv:Header/>
  <soapenv:Body>
    <ns:GetMessageRequest>
      <ns:Message>
        <tns:AuthRequest xmlns:tns="urn://x-artefacts-gnivc-ru/ais3/kkt/AuthService/types/1.0">
          <tns:AuthAppInfo>
            <tns:MasterToken>{self.MASTER_TOKEN}</tns:MasterToken>
          </tns:AuthAppInfo>
        </tns:AuthRequest>
      </ns:Message>
    </ns:GetMessageRequest>
  </soapenv:Body>
</soapenv:Envelope>"""

        async with httpx.AsyncClient(timeout=30, verify=False) as client:
            resp = await client.post(
                self.AUTH_URL,
                content=auth_xml,
                headers={"Content-Type": "text/xml; charset=utf-8"},
            )
            match = re.search(r'<Token>(.*?)</Token>', resp.text)
            if match:
                self._token = match.group(1)
                logger.info(f"Токен ФНС получен: {self._token[:10]}...")
                return self._token
            else:
                raise Exception(f"Не удалось получить токен: {resp.text[:300]}")

    async def register_income(self, inn: str, amount: float, description: str, operation_id: str) -> dict:
        """Регистрация дохода самозанятого."""
        try:
            token = await self._auth()
            now = datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%S+03:00")

            income_xml = f"""<smz:PostIncomeRequestV2 xmlns:smz="urn://x-artefacts-gnivc-ru/ais3/SMZ/SmzPartnersIntegrationService/types/1.0">
    <smz:Inn>{inn}</smz:Inn>
    <smz:RequestTime>{now}</smz:RequestTime>
    <smz:OperationTime>{now}</smz:OperationTime>
    <smz:IncomeType>FROM_INDIVIDUAL</smz:IncomeType>
    <smz:Services>
      <smz:Name>{description[:256]}</smz:Name>
      <smz:Amount>{amount}</smz:Amount>
      <smz:Quantity>1</smz:Quantity>
    </smz:Services>
    <smz:TotalAmount>{amount}</smz:TotalAmount>
    <smz:OperationUniqueId>{operation_id}</smz:OperationUniqueId>
  </smz:PostIncomeRequestV2>"""

            body_xml = f"""<ns1:SendMessageRequest xmlns:ns1="urn://x-artefacts-gnivc-ru/inplat/servin/OpenApiAsyncMessageConsumerService/types/1.0">
    <ns1:Message>{income_xml}</ns1:Message>
  </ns1:SendMessageRequest>"""

            envelope = f"""<soapenv:Envelope xmlns:soapenv="http://schemas.xmlsoap.org/soap/envelope/">
  <soapenv:Header/>
  <soapenv:Body>
    {body_xml}
  </soapenv:Body>
</soapenv:Envelope>"""

            async with httpx.AsyncClient(timeout=30, verify=False) as client:
                resp = await client.post(
                    self.API_URL,
                    content=envelope,
                    headers={
                        "Content-Type": "text/xml; charset=utf-8",
                        "FNS-OpenApi-Token": token,
                    },
                )
                match = re.search(r'<MessageId>(.*?)</MessageId>', resp.text)
                if match:
                    msg_id = match.group(1)
                    logger.info(f"Чек ФНС отправлен: inn={inn}, amount={amount}, msg_id={msg_id}")
                    return {"success": True, "message_id": msg_id}
                else:
                    logger.error(f"Ошибка ФНС: {resp.text[:500]}")
                    return {"success": False, "error": resp.text[:300]}
        except Exception as e:
            logger.error(f"Ошибка отправки чека: {e}")
            return {"success": False, "error": str(e)}

    async def cancel_receipt(self, inn: str, receipt_id: str, reason_code: str = "REFUND") -> dict:
        """Аннулирование чека."""
        try:
            token = await self._auth()

            cancel_xml = f"""<smz:PostCancelReceiptRequestV2 xmlns:smz="urn://x-artefacts-gnivc-ru/ais3/SMZ/SmzPartnersIntegrationService/types/1.0">
    <smz:Inn>{inn}</smz:Inn>
    <smz:ReceiptId>{receipt_id}</smz:ReceiptId>
    <smz:ReasonCode>{reason_code}</smz:ReasonCode>
  </smz:PostCancelReceiptRequestV2>"""

            body_xml = f"""<ns1:SendMessageRequest xmlns:ns1="urn://x-artefacts-gnivc-ru/inplat/servin/OpenApiAsyncMessageConsumerService/types/1.0">
    <ns1:Message>{cancel_xml}</ns1:Message>
  </ns1:SendMessageRequest>"""

            envelope = f"""<soapenv:Envelope xmlns:soapenv="http://schemas.xmlsoap.org/soap/envelope/">
  <soapenv:Header/>
  <soapenv:Body>
    {body_xml}
  </soapenv:Body>
</soapenv:Envelope>"""

            async with httpx.AsyncClient(timeout=30, verify=False) as client:
                resp = await client.post(
                    self.API_URL,
                    content=envelope,
                    headers={
                        "Content-Type": "text/xml; charset=utf-8",
                        "FNS-OpenApi-Token": token,
                    },
                )
                match = re.search(r'<MessageId>(.*?)</MessageId>', resp.text)
                if match:
                    logger.info(f"Чек аннулирован: inn={inn}, receipt_id={receipt_id}")
                    return {"success": True, "message_id": match.group(1)}
                else:
                    return {"success": False, "error": resp.text[:300]}
        except Exception as e:
            logger.error(f"Ошибка аннулирования: {e}")
            return {"success": False, "error": str(e)}