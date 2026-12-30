/**
 * Client-side EXIF orientation normalization + Canvas longest-edge <= 1280px JPEG compression.
 * Ensures fast LAN/cellular upload from mobile cameras without needing HTTPS or heavy raw files.
 */

function readExifOrientation(arrayBuffer) {
  const view = new DataView(arrayBuffer)
  if (view.byteLength < 12 || view.getUint16(0, false) !== 0xffd8) {
    return 1
  }
  let offset = 2
  while (offset + 4 < view.byteLength) {
    const marker = view.getUint16(offset, false)
    offset += 2
    if (marker === 0xffe1) {
      if (offset + 10 >= view.byteLength) return 1
      if (view.getUint32(offset + 2, false) !== 0x45786966) return 1
      const tiffOffset = offset + 8
      const little = view.getUint16(tiffOffset, false) === 0x4949
      const firstIfd = view.getUint32(tiffOffset + 4, little)
      const dirStart = tiffOffset + firstIfd
      if (dirStart + 2 > view.byteLength) return 1
      const entries = view.getUint16(dirStart, little)
      for (let i = 0; i < entries; i++) {
        const entryOffset = dirStart + 2 + i * 12
        if (entryOffset + 12 > view.byteLength) break
        if (view.getUint16(entryOffset, little) === 0x0112) {
          return view.getUint16(entryOffset + 8, little)
        }
      }
      return 1
    } else if ((marker & 0xff00) !== 0xff00) {
      break
    } else {
      const size = view.getUint16(offset, false)
      offset += size
    }
  }
  return 1
}

function loadImageElement(blob) {
  return new Promise((resolve, reject) => {
    const url = URL.createObjectURL(blob)
    const img = new Image()
    img.onload = () => {
      URL.revokeObjectURL(url)
      resolve(img)
    }
    img.onerror = (e) => {
      URL.revokeObjectURL(url)
      reject(new Error('无法读取所选图片文件'))
    }
    img.src = url
  })
}

export async function compressCaptureImage(file, maxEdge = 1280, quality = 0.86) {
  let source = null
  let width = 0
  let height = 0
  let usedBitmap = false

  // Modern browsers handle EXIF automatically via createImageBitmap({ imageOrientation: 'from-image' })
  if (typeof createImageBitmap === 'function') {
    try {
      source = await createImageBitmap(file, { imageOrientation: 'from-image' })
      width = source.width
      height = source.height
      usedBitmap = true
    } catch {
      source = null
    }
  }

  let orientation = 1
  if (!source) {
    try {
      const buf = await file.arrayBuffer()
      orientation = readExifOrientation(buf)
    } catch {
      orientation = 1
    }
    source = await loadImageElement(file)
    width = source.naturalWidth || source.width
    height = source.naturalHeight || source.height
  }

  const swapDims = !usedBitmap && orientation >= 5 && orientation <= 8
  const naturalW = swapDims ? height : width
  const naturalH = swapDims ? width : height
  const longest = Math.max(naturalW, naturalH, 1)
  const scale = longest > maxEdge ? maxEdge / longest : 1

  const outW = Math.max(1, Math.round(naturalW * scale))
  const outH = Math.max(1, Math.round(naturalH * scale))

  const canvas = document.createElement('canvas')
  canvas.width = outW
  canvas.height = outH
  const ctx = canvas.getContext('2d')
  ctx.fillStyle = '#F8FAFC'
  ctx.fillRect(0, 0, outW, outH)

  if (!usedBitmap && orientation > 1) {
    ctx.save()
    switch (orientation) {
      case 2: ctx.transform(-1, 0, 0, 1, outW, 0); break
      case 3: ctx.transform(-1, 0, 0, -1, outW, outH); break
      case 4: ctx.transform(1, 0, 0, -1, 0, outH); break
      case 5: ctx.transform(0, 1, 1, 0, 0, 0); break
      case 6: ctx.transform(0, 1, -1, 0, outW, 0); break
      case 7: ctx.transform(0, -1, -1, 0, outW, outH); break
      case 8: ctx.transform(0, -1, 1, 0, 0, outH); break
      default: break
    }
    const drawW = swapDims ? outH : outW
    const drawH = swapDims ? outW : outH
    ctx.drawImage(source, 0, 0, drawW, drawH)
    ctx.restore()
  } else {
    ctx.drawImage(source, 0, 0, outW, outH)
  }

  if (usedBitmap && typeof source.close === 'function') {
    source.close()
  }

  const blob = await new Promise((resolve, reject) => {
    canvas.toBlob(
      (b) => (b ? resolve(b) : reject(new Error('图片压缩失败'))),
      'image/jpeg',
      quality
    )
  })

  const previewUrl = URL.createObjectURL(blob)
  const safeBase = (file.name || 'capture').replace(/\.[^.]+$/, '')
  return {
    blob,
    name: `${safeBase}.jpg`,
    previewUrl,
    width: outW,
    height: outH,
    originalSize: file.size,
    compressedSize: blob.size,
  }
}

export function formatBytes(bytes) {
  if (!bytes) return '0 KB'
  if (bytes < 1024 * 1024) return `${Math.max(1, Math.round(bytes / 1024))} KB`
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`
}
