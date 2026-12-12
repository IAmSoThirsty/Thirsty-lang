"""Node implementation of the governed bounded UTF-8 line cursor."""

from utf.thirsty_lang.file_lines import (
    DEFAULT_CHUNK_BYTES,
    MAX_CHUNK_BYTES,
    MAX_LINE_BYTES,
)
from utf.thirsty_lang.js_input import (
    CHECK_FILE_LINES,
    FILE_CHUNK_BYTES_PER_STEP,
    FILE_CHUNK_MAX_OFFSET,
    FILE_LINES_MODULE,
    READ_FILE_LINE_CHUNK,
)

FILE_LINES_RUNTIME = rf"""
__stdlib.set('{FILE_LINES_MODULE}', () => new Map([
  ['read', __stdlibFunction((path, chunk = {DEFAULT_CHUNK_BYTES}n, limit = {MAX_LINE_BYTES}n) => {{
    __inputPath(path);
    const parts = path.split('/');
    const device = /^(?:CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³]|CON[Iİı]N\$|CONOUT\$)$/i;
    if (parts.length > 64 || parts.some(part => !part || part === '.' || part === '..' ||
        /[. ]$/.test(part) || /[\\:*?"<>|\x00-\x1f\uD800-\uDFFF]/u.test(part) ||
        device.test(part.split('.', 1)[0]))) {{
      throw new TypeError('Expected a portable relative file path');
    }}
    if (typeof chunk !== 'bigint' || chunk < 1n || chunk > {MAX_CHUNK_BYTES}n) {{
      throw new RangeError('File line chunk size must be an Int from 1 to {MAX_CHUNK_BYTES}');
    }}
    if (typeof limit !== 'bigint' || limit < 1n || limit > {MAX_LINE_BYTES}n) {{
      throw new RangeError('File line limit must be an Int from 1 to {MAX_LINE_BYTES}');
    }}
    const chunkBytes = Number(chunk), maxLine = Number(limit);
    const decoder = new TextDecoder('utf-8', {{fatal: true, ignoreBOM: true}});
    const empty = Buffer.alloc(0);
    return __makeUnfold({{data: empty, index: 0, offset: 0n, eof: false}}, state => {{
      if (state.eof) return null;
      let {{data, index, offset}} = state;
      if (index < data.length) __readInput('{CHECK_FILE_LINES}', {{value: path}});
      let output = empty, size = 0;
      while (true) {{
        const end = data.indexOf(10, index);
        const stop = end === -1 ? data.length : end;
        const total = size + stop - index;
        if (total > maxLine) throw new RangeError('UTF-8 file line exceeds its byte limit');
        if (total > output.length) {{
          const capacity = Math.min(maxLine, Math.max(total, 256, output.length * 2));
          const expanded = Buffer.allocUnsafe(capacity);
          output.copy(expanded, 0, 0, size);
          output = expanded;
        }}
        data.copy(output, size, index, stop);
        size = total;
        if (end !== -1) {{
          if (size && output[size - 1] === 13) size--;
          return [decoder.decode(output.subarray(0, size)), {{data, index: end + 1, offset, eof: false}}];
        }}
        if (offset > {FILE_CHUNK_MAX_OFFSET}n) throw new RangeError('File chunk offset is outside the supported Int range');
        const hex = __readInput('{READ_FILE_LINE_CHUNK}', {{value: path, offset: String(offset), limit: chunkBytes}});
        if (hex.length > 2 * chunkBytes) __failTerminal('File line chunk exceeds its requested read limit');
        data = Buffer.from(hex, 'hex');
        if (!data.length) {{
          if (!size) return null;
          return [
            decoder.decode(output.subarray(0, size)), {{data: empty, index: 0, offset, eof: true}}
          ];
        }}
        for (let i = 0; i < data.length; i += {FILE_CHUNK_BYTES_PER_STEP}) __step('UTF-8 file line chunk');
        offset += BigInt(data.length);
        index = 0;
      }}
    }});
  }}, 1, 3)],
]));
"""
