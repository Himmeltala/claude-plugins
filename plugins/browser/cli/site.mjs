#!/usr/bin/env node
// 通用站点命令入口：站点与操作全部来自注册表。

import process from 'node:process'
import { runSiteCli } from './lib/site-cli.mjs'
import { sites } from './sites/index.mjs'

process.exit(await runSiteCli(process.argv.slice(2), { sites }))
