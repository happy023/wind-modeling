# 本地建模

本地模型由 windchill-skill 的 wc model 处理。远程建模由 wc model 直接调用平台 HTTP API。wind-modeling 保留独立的 workers 和 run 命令，不捆绑本地引擎。
