## 下载后端项目所有依赖

- 进入后端项目目录date-agent-backend下，运行命令：uv sync

## 通过docker安装相关中断件并启动服务
- 启动window版本docker（docker desktop）
- 进入docker_windows目录下执行：docker compose up -d

## 构建知识库

- 运行构建脚本：app/scripts/build_meta_knowledge.py

## 运行后端项目

- 运行启动脚本： main.py

## 运行前端项目

- 进入前端项目目录date-agent-frontend下，运行：

## 访问测试

- 浏览器上访问： http://127.0.0.1:5173/
- 搜索：相关问题
  - 统计华北地区销售总额
  - 统计2025年各地区销售总额
  - 统计2025年各个商品的销量
  - 统计各地区销量排名前三的商品