# 站点结构探测记录

探测时间：2026-12-10。站点：<https://www.zjjjzx.com>（nginx + PHP，服务端渲染，无需登录）。

## 入口与响应

| 路径 | 说明 |
| --- | --- |
| `/` 或 `/index.php` | 补课需求列表，一次返回全部在架需求（约 82 条），无分页 |
| `/teacher/` | 教师简历列表，每页 10 条，`?page=N` 分页，当前 22 页 |
| `/parent/` | 家长发布需求的宣传页，含客服二维码，无数据接口 |
| `/robots.txt`、`/sitemap.xml` | 404 |

HTTP 为明文跳转 HTTPS；正常 UA 下无验证码、无频率限制，单请求约 0.3 秒。站点未提供 JSON 接口或详情页，全部数据内联在列表 HTML 中。

## 需求单筛选参数

`GET /?city=杭州市`、`?mode=online`、`?fulltime=1`、`?institution=1`、`?non_zhejiang=1`、`?search=数学`。城市支持「杭州市」等全称。筛选可组合，服务端过滤。

## 需求单卡片

```html
<div class="job-card job-card-pinned"
     data-job-id="5344"
     data-publish-date="2026-12-07 12:09:39"
     data-job-number="d8552"
     data-salary="140元/次，2h"
     data-address="#鄞州区东海花园地图"
     data-teaching-mode="线下"
     data-grade="5年级"
     data-subject="英语"
     data-gender="男"
     data-teaching-time="一周1次，每次2小时，周末协商"
     data-requirements="……"
     data-student-situation=""
     data-service-fee="210元"
     data-is-fulltime="0" data-is-institution="0"
     data-non-zhejiang="0" data-is-pinned="1">
  <h3 class="job-title">5年级 - 英语</h3>
  <span class="job-price">140元/次，2h</span>
  <div class="job-details"><span class="info-label">城市：</span>
    <span class="info-value">宁波市 - #鄞州区东海花园地图</span></div>
</div>
```

要点：

- 唯一标识为 `data-job-number`（如 `d8552`），`data-job-id` 为站内数字主键。
- 城市只出现在「城市：」标签的文本中，需从 `宁波市 - #地址地图` 拆分。
- `data-gender` 是**学生性别**，不是教师性别要求。
- 地址以 `#` 开头、以「地图」结尾，属于站点占位写法，需清洗。
- 课酬格式混杂：`140元/次，2h`、`100-120元/小时`、`老师报价`、`课费的40%…`，需容错解析。

## 教师简历卡片

```html
<div class="teacher-card">
  <img class="teacher-photo" src="../uploads/teacher_photos/teacher_318_23286d...jpg">
  <span class="teacher-name">张老师</span>
  <span class="education-tag">本科</span>
  <span class="pin-tag">置顶</span>
  <span class="info-label">性别：</span><span class="info-value">女</span>
  ... 学校 / 专业 / 可教科目 / 授课方式 / 意向城市 ...
  <div class="teacher-section"><span class="teacher-section-label">教学经验</span>…</div>
  <div class="teacher-section"><span class="teacher-section-label">自我介绍</span>…</div>
  <div class="teacher-section"><span class="teacher-section-label">证书资质</span>…</div>
</div>
```

要点：

- 卡片无 `data-*` 与详情页，字段必须以 `.info-label` 与相邻 `.info-value` 成对解析。
- 照片文件名 `teacher_<id>_<hash>.<ext>`，`<id>` 可作稳定主键；无照片时用 `img/default-avatar.png`。
- 意向城市可能有多个；可教科目以顿号/逗号分隔。
- 分页上限取自 `.pagination` 链接，最大页当前 22。
- 部分简历姓名字段就是「老师」，属于站点匿名展示，不是解析错误。

## 图片资源

- 教师照片：`https://www.zjjjzx.com/uploads/teacher_photos/...`，单张 0.5MB 量级，缓存头 `max-age=2592000`。
- 客服二维码：`https://www.zjjjzx.com/uploads/site/contact_qr_20260617152611_b9e29e7e.jpg`。
- 无头像列表接口，逐张按需下载并本地缓存即可。

## 访问约定

- 默认请求间隔 0.8 秒，失败退避重试，最多 2 次。
- 全量抓取约 24 次请求；教师页 22 页 + 需求页 1 页。
- 站点无 robots.txt；仍按个人低频使用处理，不并发轰炸。
