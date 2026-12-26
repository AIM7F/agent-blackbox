// The backend always verifies the whole file. This bounded view is for reading only.
type Line = { kind: 'added' | 'deleted' | 'same'; text: string; before?: number; after?: number }

function lines(text: string | null) {
  return !text ? [] : text.split(/\r\n?|\n/)
}

export function diffLines(before: string | null, after: string | null): Line[] | null {
  const a = lines(before)
  const b = lines(after)
  if (a.length + b.length > 3500) return null
  let start = 0
  let left = a.length
  let right = b.length
  while (start < left && start < right && a[start] === b[start]) start++
  while (start < left && start < right && a[left - 1] === b[right - 1]) {
    --left
    --right
  }
  const width = right - start + 1
  if ((left - start + 1) * width > 450_000) return null
  const length = new Uint16Array((left - start + 1) * width)
  const cell = (row: number, column: number) => (row - start) * width + column - start
  for (let i = left - 1; i >= start; --i) {
    for (let j = right - 1; j >= start; --j) {
      length[cell(i, j)] = a[i] === b[j] ? length[cell(i + 1, j + 1)] + 1
        : Math.max(length[cell(i + 1, j)], length[cell(i, j + 1)])
    }
  }
  const result: Line[] = []
  for (let n = 0; n < start; n++) {
    result.push({ kind: 'same', text: a[n], before: n + 1, after: n + 1 })
  }
  let i = start
  let j = start
  // Never match into the common suffix. Repeated lines at its boundary
  // could otherwise consume just one side and leave the other cursor stuck.
  while (i < left || j < right) {
    if (i < left && j < right && a[i] === b[j]) {
      result.push({ kind: 'same', text: a[i], before: i + 1, after: j + 1 })
      i++
      j++
    } else if (i < left && (j >= right || length[cell(i + 1, j)] >= length[cell(i, j + 1)])) {
      result.push({ kind: 'deleted', text: a[i], before: i + 1 })
      i++
    } else {
      result.push({ kind: 'added', text: b[j], after: j + 1 })
      j++
    }
  }
  for (let n = 0; n < a.length - left; n++) {
    result.push({ kind: 'same', text: a[left + n], before: left + n + 1, after: right + n + 1 })
  }
  return result
}

