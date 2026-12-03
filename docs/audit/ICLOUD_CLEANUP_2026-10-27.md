# iCloud 清理与 U 盘推出记录（2026-10-27）

> 历史审计记录：状态和代码定位以记录日期为准。本文不构成当前执行指令；当前方法与代码对应关系见 [方法核对](../METHODS_CODE_AUDIT.md)。

执行前对 `africa pavement` 逐文件查询 macOS File Provider：除 `.DS_Store` 外，原有 163 个文件均报告 `isUploaded=1, isUploading=0`。本记录完成后，对剩余 162 个正式文件复查，均报告相同状态。这是本机 File Provider 的上传状态，不等于独立从 iCloud 网页重新下载验证。

## 气象 ZIP

- 删除根目录 `气象数据raw.zip`（2,248,401,348 字节；SHA-256 `77607e8905383997c6939a21750d89cfed8bcc25792a632f5bb9c0049ac538c2`）。用户确认仅需筛选后的气象文件，允许删除其他情景。
- ZIP 有 199 个 NetCDF；其中 30 个论文与当前审稿核验候选文件已归档到 `01_sources/climate/CORDEX_AFR44_SMHI-RCA4_v1/`，且查询时显示已上传。其他 169 个 NetCDF 未保留，属于删除 ZIP 时一并舍弃的非选定情景。30 文件的筛选与逐文件 SHA 仍见 iCloud `05_manifests/CORDEX_SELECTION_2026-10-27.md`、`CORDEX_SHA256_2026-10-27.csv`。
- 未删除 `01_sources/boundaries` 下的 GADM 原始 ZIP，也未删除 `02_derived_checkpoints`、`03_legacy_results` 内有溯源价值的旧结果 ZIP。

## 旧“中间数据”

- 将 `中间数据` 的 `health_facility_pw_delta_t.gpkg` 与 3 个 `R3_*` 汇总 CSV 原位移动（非复制）至 `03_legacy_results/legacy_intermediate_2026-10-27/`，随后移除空 `中间数据` 文件夹。
- 移动后 GPKG SHA-256 仍为 `e38c868fb18e826991bbc8a015de80526e3d099c7ecb3616550aeeae637a7a17`。永久医疗设施 CSV 与其 README/manifest 保留在 `01_sources/health_facilities/legacy_gpkg_reconstruction_v1/`，manifest 的源路径已更新。

## 外接盘

`diskutil eject /dev/disk4` 返回 `Disk /dev/disk4 ejected`；后续 `diskutil list external` 无设备条目。未删除 U 盘内容。