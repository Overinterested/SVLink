import type { SvlinkPublicConfig } from '../services/systemConfigService';
import { DEFAULT_SVLINK_CONFIG } from '../services/systemConfigService';

export async function validateUpload(file: File, config: SvlinkPublicConfig = DEFAULT_SVLINK_CONFIG): Promise<void> {
  if (file.size >= config.maxUploadBytes) throw new Error(`Uploaded files must be smaller than ${config.maxUploadBytes.toLocaleString()} bytes.`);
  const name = file.name.toLowerCase();
  const vcf = /\.vcf(?:\.gz|\.bgz)?$/.test(name);
  if (!vcf && !name.endsWith('.bed')) throw new Error('Only SV VCF or BED files are accepted.');
  if (!file.size) throw new Error('The input file is empty.');
  if (typeof file.stream !== 'function' || typeof TextDecoderStream === 'undefined') throw new Error('This browser cannot validate file streams safely. Use a current browser or the local tools. No file was uploaded.');
  let stream = file.stream();
  if (/\.(?:gz|bgz)$/.test(name)) {
    if (typeof DecompressionStream === 'undefined') throw new Error('This browser cannot validate gzip VCF safely. Decompress and remove sample data locally, or use a current browser. No file was uploaded.');
    stream = stream.pipeThrough(new DecompressionStream('gzip'));
  }
  const reader = stream.pipeThrough(new TextDecoderStream()).getReader();
  let pending = '';
  const inspect = (line: string) => {
    if (vcf) {
      if (line.startsWith('#CHROM')) {
        const fields = line.split('\t', 9);
        if (fields.slice(0, 8).join('\t') !== '#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO' || (fields.length > 8 && fields[8] !== 'FORMAT')) throw new Error('VCF requires the eight site columns, optionally followed by FORMAT and sample columns.');
        return true;
      }
      if (line && !line.startsWith('#')) throw new Error('A VCF #CHROM header is required before data records.');
    } else if (line && !line.startsWith('#') && !/^(?:track|browser)\b/.test(line)) {
      const fields = line.split('\t');
      if (fields.length < 3 || !/^\d+$/.test(fields[1]) || !/^\d+$/.test(fields[2])) throw new Error('BED requires tab-separated chromosome, start and end columns.');
      return true;
    }
    return false;
  };
  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      pending += value;
      let end: number;
      while ((end = pending.indexOf('\n')) >= 0) {
        const line = pending.slice(0, end).replace(/\r$/, ''); pending = pending.slice(end + 1);
        if (inspect(line)) return;
      }
      if (pending.length > 1024 * 1024) throw new Error('The input header line is too long to validate safely.');
    }
    if (pending && inspect(pending.replace(/\r$/, ''))) return;
    throw new Error(vcf ? 'A VCF #CHROM header is required.' : 'No BED interval was found.');
  } finally { await reader.cancel().catch(() => undefined); reader.releaseLock(); }
}
