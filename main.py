from __future__ import annotations

import os
import sys
import time
import requests
from dotenv import load_dotenv

SIGN_URL = "https://sg-hk4e-api.hoyolab.com/event/sol/sign"
ACT_ID = "e202102251931481"
RETRYABLE_STATUS_CODES = {429, 500, 502, 503, 504}
RETRY_DELAYS = (5, 15, 30)


def send_discord(message: str, webhook_url: str | None) -> None:
    """디스코드 웹후크가 설정되어 있으면 알림을 전송합니다."""
    if not webhook_url:
        return
    try:
        res = requests.post(webhook_url, json={"content": message}, timeout=15)
        res.raise_for_status()
        print("디스코드 알림 전송 완료!")
    except requests.RequestException as e:
        print(f"디스코드 알림 전송 실패: {e}")


def _get_retry_delay(response: requests.Response | None, default_delay: int) -> int:
    if response is None:
        return default_delay
    retry_after = response.headers.get("Retry-After", "")
    if retry_after.isdigit():
        return min(max(int(retry_after), default_delay), 60)
    return default_delay


def post_checkin(
    headers: dict[str, str],
    retry_delays: tuple[int, ...] = RETRY_DELAYS,
    sleep_fn=time.sleep,
) -> dict:
    """일시적 서버/네트워크 오류 시 지수적 대기 후 재시도하며 출석 요청을 보냅니다."""
    total_retries = len(retry_delays)
    for attempt, delay in enumerate((*retry_delays, None), start=1):
        try:
            sign_res = requests.post(
                SIGN_URL,
                params={"lang": "ko-kr"},
                json={"act_id": ACT_ID},
                headers=headers,
                timeout=15,
            )
            sign_res.raise_for_status()
            return sign_res.json()
        except (requests.RequestException, ValueError) as e:
            if delay is None:
                raise
            if isinstance(e, requests.HTTPError):
                status_code = e.response.status_code if e.response is not None else None
                if status_code not in RETRYABLE_STATUS_CODES:
                    raise
                wait_seconds = _get_retry_delay(e.response, delay)
                reason = f"일시적 서버 오류 (HTTP {status_code})"
            elif isinstance(e, (requests.ConnectionError, requests.Timeout, ValueError)):
                wait_seconds = delay
                reason = f"네트워크/응답 오류 ({e})"
            else:
                raise

            print(
                f"{reason}, {wait_seconds}초 후 재시도합니다 ({attempt}/{total_retries})..."
            )
            sleep_fn(wait_seconds)

    raise RuntimeError("unreachable")


def main() -> int:
    # 1. 환경변수(.env 또는 GitHub Secrets)에서 쿠키와 웹후크 주소 꺼내기
    load_dotenv()
    my_cookie = os.getenv("HOYOLAB_COOKIES")
    webhook_url = os.getenv("DISCORD_WEBHOOK")

    if not my_cookie:
        err_msg = "hoyolab 원신 출석체크 실패! (사유: HOYOLAB_COOKIES 환경변수가 설정되지 않았습니다.)"
        print(err_msg)
        send_discord(err_msg, webhook_url)
        return 1

    # 2. 호요랩 출석 요청 헤더 설정
    headers = {
        "Cookie": my_cookie,
        "User-Agent": "Mozilla/5.0",
        "Referer": "https://act.hoyolab.com/",
        "Origin": "https://act.hoyolab.com",
    }

    # 3. 오늘 출석 도장 찍기 (POST 요청, 일시 오류 시 자동 재시도)
    try:
        result = post_checkin(headers)
    except (requests.RequestException, ValueError) as e:
        err_msg = f"hoyolab 원신 출석체크 실패! (네트워크/응답 오류: {e})"
        print(err_msg)
        send_discord(err_msg, webhook_url)
        return 1

    print(result)

    # 4. 응답 확인 후 디스코드에 알림 전송
    success_message = "hoyolab 원신 출석체크 성공!"
    already_message = "hoyolab 원신 출석체크 이미 완료!"
    failure_message = "hoyolab 원신 출석체크 실패!"

    ret_code = result.get("retcode")

    if ret_code == 0:
        msg = success_message
        print(msg)
        send_discord(msg, webhook_url)
        return 0
    if ret_code == -5003:
        msg = already_message
        print(msg)
        send_discord(msg, webhook_url)
        return 0

    msg = f"{failure_message} (사유: {result.get('message')})"
    print(msg)
    send_discord(msg, webhook_url)
    return 1


if __name__ == "__main__":
    sys.exit(main())
