# Tiger Brokers 参考连接器

本连接器是独立 Python 程序。它使用设备上已有的 Tiger OpenAPI SDK 和用户配置。
TradeResearch 客户端读取同目录的 `connector.json`，只调用本机连接器协议。

1. 准备权限为 `0600` 的纸面和实盘 Tiger 配置及独立的本机令牌文件。令牌可
   用 `(umask 077 && openssl rand -hex 32 > token)` 生成。
2. 用安装了 Tiger SDK 的 Python 启动服务。端口需与清单一致。

   ```sh
   python -B serve.py --paper-config /path/to/paper.properties \
     --live-config /path/to/live.properties --token-file /path/to/token
   ```

3. 在本机 TradeResearch Web 的数据源设置中选「安装连接器」，选择
   `connector.json`。添加数据源时选择 Tiger 模板，可勾选纸面和实盘，
   分别填写本机连接器令牌。Tiger 私钥继续由独立程序从配置文件读取。
4. 到交易台对应的模式挂接账户并检查连接。报价探测接受股票代码。
   账户读取显示近期订单样本和股票持仓的条数。服务只绑定回环地址；
   本机令牌用来访问该进程，不能代替券商凭据。

本示例提供只读连接、报价探测和账户读回。订单执行、账本持久化与完整对账尚未接线。
