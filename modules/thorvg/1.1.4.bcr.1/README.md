# ThorVG 1.1.4

使用官方发布的 `thorvg-1.1.4.tar.xz`，并随上游迁移到 `src/modules`，包含内置 JPG、PNG、WebP 解码器及 GIF 加载器、保存器。

## 补丁用途

- `thorvg-cff-freetype.patch`：以 FreeType 替换 OTF/CFF 字形解析器。上游 1.1.4 已改善 CID 字体和 hint mask 处理，但仍明确拒绝 CFF2，并跳过 CFF 的双字节转义指令。需要更完整的 OTF/CFF/CFF2 字体支持时保留；普通 CFF 字体不一定需要它。补丁保留上游缺字字形行为，并在字体数据释放前关闭 FreeType face/library。
- `thorvg-font-collections.patch`：读取 TTC/OTC 集合的第一个字体，并使 SFNT 表目录查询（包括 `kern` 表查找）使用该字体的目录偏移，并校验 `kern` 目录范围及表项。1.1.4 识别 `.ttc`/`.otc` 扩展名，但原生解析器仍只接受独立 TTF/OTF 文件头。此补丁不提供集合内字体选择 API。
- `thorvg-svg-transparent-paint.patch`：将 SVG `fill`、`stroke` 的 `transparent`（不区分大小写）作为不绘制处理。1.1.4 已支持颜色 alpha，但尚未解析这个关键字。

原 `thorvg-freetype-module.patch` 只添加 Bazel 依赖，已直接并入注册表和 overlay 的 `MODULE.bazel`；`BUILD.bazel` 的 FreeType 依赖也直接配置在 overlay 中，无需再维护构建文件补丁。移除 FreeType 字形补丁时，应同时移除这两处依赖。

## 回归测试

`@thorvg//:test_initializer` 运行上游初始化测试。

`@thorvg//:test_patches` 使用上游字体资源验证 OTF 字形和缺字渲染、TTC/OTC 首字体与独立字体的像素一致性、非法集合头拒绝，以及继承不透明颜色时透明 SVG 填充和描边的背景保持。集合数据在测试中由字体资源构造，无需系统字体。CFF2 的必要性结论来自上游解析器检查，此测试未包含 CFF2 字体资源。

字体资源通过 `rlocationpath` 和 Bazel C++ runfiles API 定位，兼容 Windows 默认的 manifest 模式与其他平台的资源目录模式。
