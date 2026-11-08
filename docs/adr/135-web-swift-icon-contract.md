# ADR-135：Web 与 Swift 共用语义模块图标契约

> **编号迁移说明：** 本文原文件名为 `067-web-swift-icon-contract.md`。因 ADR-067
> 已用于联邦传输控制面，本文迁移为 ADR-135；决策内容不因重编号改变。

## 状态

已接受，Web 迁移到 React shell 后继续适用。

## 背景

模块注册表由 React Web 与 Swift 客户端共用，模块同时有 `icon` 和 `sfSymbol`。
Swift 用 `Image(systemName:)`；Manager Web 不能加载 SF Symbols 字体，因此由
`static/vendor/web-app/compat/core/icons.js` 提供语义 SVG 注册表。

## 决策

1. 跨客户端复用语义身份而不是原生图片；`sfSymbol` 是跨客户端契约，
   `server.rack` 是 `server_operations`、Manager 快捷入口和服务器设置的
   规范符号。保证语义和视觉一致，不要求像素相同。
2. `static/config/modules.json` 是唯一模块注册源；新模块必须提供支持的
   `sfSymbol`。`icon` 仅保留给仍消费该兼容字段的客户端，不作为 React 图标。
3. React Web 按 `sfSymbol` 从共享 SVG 注册表渲染；Web surfaces 可以有不同的
   DOM 适配器，但不能各自硬编码图形。
4. Swift 继续渲染 `Image(systemName: module.sfSymbol)`，仅在符号缺失/不可用时
   使用 `icon`；快捷入口若对应模块，应使用注册表条目。
5. FactorTester launcher/favicon 仍是独立品牌资产契约，不能被 `server.rack`
   替换，Web 不能复制 Swift app icon 或 `Assets.xcassets`。

## 分阶段迁移与验收

Web 首页已迁移到 React shell，图标注册表通过显式兼容资产入口提供。
保持 `/api/modules` 投影同步。未知符号必须有可访问且确定的回退，不得破坏
导航；Web bundle 不得加载 SF Symbols 字体或 Swift 资产目录。
