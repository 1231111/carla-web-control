import { runModuleCommand } from '../../../../tools/module.mjs'
runModuleCommand('reports', ['test', ...process.argv.slice(2)])
