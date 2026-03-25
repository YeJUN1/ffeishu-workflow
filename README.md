# Feishu Workflow Trigger

这是一个最小可运行的 Python 网址触发器实现，配置如下：

- 触发模式：同步触发器
- 工作流触发超时时间：10000ms
- 请求 Body：JSON
- 鉴权方式：无鉴权
- 飞书回调地址：`https://open.feishu.cn/anycross/trigger/callback/MGU4MmM4MWIwZmJiN2NjNmZiMDIxYjQ5YTllZWRjNTMx`

## 方式一：直接调用飞书回调地址

这更接近你补充的文档场景。飞书“测试获取触发返回数据”里看到的 `method`、`path`、`query`、`headers`、`body` 这类字段，是飞书在收到回调请求后自动解析出来的，不需要你自己手工拼装成示例里的结构。

直接发送一次 JSON 请求即可：

```bash
conda activate feishu-integration-platform
python trigger_callback.py
```

说明：脚本默认会等待 `15000ms`，这是为了让你拿到飞书实际返回的超时错误体；工作流本身的同步超时仍然是你配置的 `10000ms`。

自定义请求体：

```bash
python trigger_callback.py \
  --payload '{"event":"demo","source":"local","message":"hello"}'
```

或从文件读取：

```bash
python trigger_callback.py --payload-file payload.json
```

## 方式二：启动本地中转服务

如果你后面希望“外部系统先打到你自己的接口，再由你的接口转发到飞书”，再使用下面这个服务。

先激活环境：

```bash
conda activate feishu-integration-platform
```

安装依赖：

```bash
pip install -r requirements.txt
```

启动服务：

```bash
python app.py
```

默认监听地址：

```text
http://0.0.0.0:8080/trigger
```

## Python 版微信回调校验

如果你不想把“判断 POST + 验 signature + 验 msg_signature”放在飞书节点里，现在已经有一个 Python 版本接口：

```text
http://127.0.0.1:8080/wechat-shop/webhook
```

先配置 token：

```bash
python app.py
```

项目里已经写入以下默认配置，启动时会自动读取：

```python
WECHAT_SHOP_TOKEN = "o39wCXztfZlbQ8LUyyAFwajK9oe"
WECHAT_APPID = "wx3ad4ec26fb7d025e"
WECHAT_ENCODING_AES_KEY = "Gwa1rRFieF4UyKlIu9bGDzRtQnVf2OLr19ov50khqPO"
```

配置文件位置：
- [project_config.py](/Users/junye/Documents/code/visualstudio/feishu-workflow/project_config.py)

其中也包含一份你提供的微信事件样例，变量名是 `WECHAT_SAMPLE_EVENT`，后面做解密和订单解析时可以直接复用。

这个接口会按下面顺序处理：

1. 只允许 `POST`
2. 校验查询参数里的 `timestamp`、`nonce`、`signature`、`msg_signature`
3. 校验 JSON body 里的 `Encrypt`
4. 先算 `signature = sha1(sort(token, timestamp, nonce))`
5. 再算 `msg_signature = sha1(sort(token, timestamp, nonce, Encrypt))`

校验通过会返回：

```json
{
  "ok": true,
  "message": "POST method, signature, and msg_signature verified."
}
```

## 测试

```bash
curl -X POST 'http://127.0.0.1:8080/trigger' \
  -H 'Content-Type: application/json' \
  -d '{"event":"hello","source":"demo"}'
```

如果你要测试完整的微信回调校验 + 解密 + appid 校验链路，直接运行：

```bash
python test_wechat_webhook.py
```

它会自动：
- 生成合法的 `Encrypt`
- 生成正确的 `signature`
- 生成正确的 `msg_signature`
- 调用本地 `/wechat-shop/webhook`

如果服务已启动，正常会看到：

```text
HTTP 200
```

当前 Python 逻辑在通过验签、解密、JSON 解析、appid 校验后，还会继续：

1. 验证事件类型必须是 `channels_ec_order_pay`
2. 提取订单字段
3. 按事件类型分发处理

成功后返回里会包含：

```json
{
  "event_data": {
    "event": "channels_ec_order_pay",
    "openid": "OPENID",
    "order_id": "3724475919730349312",
    "pay_time": 1658509200,
    "settle_time": 1662480000
  }
}
```

现在已经实现了 Python 版“推送事件类型”分支：

- `channels_ec_order_pay` -> `order_pay`
- `channels_ec_order_settle` -> `order_settle`
- 包含 `aftersale` 的事件 -> `aftersale`

默认行为：

- 事件会写入本地：
  - `data/events/order_pay.jsonl`
  - `data/events/order_settle.jsonl`
  - `data/events/aftersale.jsonl`

## 可选环境变量

- `FEISHU_CALLBACK_URL`：覆盖默认飞书回调地址
- `FEISHU_TIMEOUT_MS`：覆盖默认超时时间，默认 `10000`
- `WECHAT_SHOP_TOKEN`：微信回调验签 token
- `WECHAT_APPID`：微信 appid
- `WECHAT_ENCODING_AES_KEY`：微信 EncodingAESKey
- `HOST`：服务监听地址，默认 `0.0.0.0`
- `PORT`：服务监听端口，默认 `8080`
