import requests
resp = requests.post(
    'https://developer.paytmmoney.com/accounts/v2/gettoken',
    json={
        'api_key': '28aaa18ad5d348168df467ac9c58461b',
        'api_secret_key': '4b2740420c6e4c8fa921b788badb35d7',
        'request_token': '8d7a2951c3714b60803a7afd460d074a
'
    }
)
print(resp.json()['eyJ0eXAiOiJKV1QiLCJhbGciOiJIUzI1NiJ9.eyJhdWQiOiJtZXJjaGFudCIsImlzcyI6InBheXRtbW9uZXkiLCJpZCI6MTc4NjUyOSwiZXhwIjoxNzgwNTk3Nzk5fQ.7xtWV-Xzbr2ysAvB_mnDRgXrqkCD8gwpmfpQqldZPw4
'])
