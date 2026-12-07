"""旧世代 Casio BLE 腕時計 (GB-6900AA 系) の UUID 定義.

Gadgetbridge (CasioConstants.java) と Bluewatcher の実装を参考にしている.
"""


def casio_uuid(short: int) -> str:
    return f"26eb{short:04x}-b012-49a8-b1f8-394fb2032b0f"


def sig_uuid(short: int) -> str:
    return f"0000{short:04x}-0000-1000-8000-00805f9b34fb"


# --- Casio 独自サービス (腕時計側にある) ---
CASIO_VIRTUAL_SERVER_SERVICE = casio_uuid(0x0007)
CASIO_VIRTUAL_SERVER_FEATURES = casio_uuid(0x0008)  # 機能フラグを書き込む
CASIO_A_NOT_W_REQ_NOT = casio_uuid(0x0009)  # 腕時計からの要求 (notify/indicate)
CASIO_A_NOT_COM_SET_NOT = casio_uuid(0x000A)  # 腕時計からの通知 (notify/indicate)
CASIO_SETTING_FOR_BLE = casio_uuid(0x000F)  # 接続パラメータ設定

# Casio 独自の Current Time サービス (標準の 0x1805 ではない)
CASIO_CURRENT_TIME_SERVICE = casio_uuid(0x0002)
CURRENT_TIME = sig_uuid(0x2A2B)
LOCAL_TIME_INFORMATION = sig_uuid(0x2A0F)

# --- 標準サービス ---
LINK_LOSS_SERVICE = sig_uuid(0x1803)
ALERT_LEVEL = sig_uuid(0x2A06)

# 26eb0008 に書く機能フラグ: 1=Current Time, 2=Alert Notification,
# 4=Phone Alert Status, 8=Immediate Alert
VIRTUAL_SERVER_FEATURES_VALUE = bytes([0x0F, 0x00])

# notification の serviceId
SERVICE_ID_INIT = 0
SERVICE_ID_CURRENT_TIME = 2
SERVICE_ID_VIRTUAL_SERVER = 7

# serviceId=2 のときの value
REQ_CURRENT_TIME = 1
REQ_LOCAL_TIME_INFO = 2

# Gadgetbridge の InitOperation と同じ接続パラメータ
BLE_SETTING_CONN_INTERVAL = 300
BLE_SETTING_SLAVE_LATENCY = 2

# 腕時計のアドバタイズ名 (例: "CASIO GB-6900A*")
DEVICE_NAME_PREFIX = "CASIO"
