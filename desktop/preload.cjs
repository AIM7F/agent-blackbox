'use strict'
const { contextBridge, ipcRenderer } = require('electron')

contextBridge.exposeInMainWorld('blackbox', {
  async invoke(method, params = {}) {
    const reply = await ipcRenderer.invoke('blackbox:request', method, params)
    if (!reply.ok) throw new Error(reply.message)
    return reply.result
  }
})
