import { runModuleCommand } from '../../../../tools/module.mjs'
runModuleCommand('service-consoles', ['test', ...process.argv.slice(2)])
