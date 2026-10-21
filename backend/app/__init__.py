# 使用作業系統的憑證清單驗證 HTTPS 連線，而不是 Python 內建的那份。
# 防毒軟體（例如 Avast）會攔截並重新簽署 HTTPS 連線，它的根憑證只在系統清單裡，
# 不這樣做的話呼叫 Groq 會出現 CERTIFICATE_VERIFY_FAILED。
import truststore

truststore.inject_into_ssl()
