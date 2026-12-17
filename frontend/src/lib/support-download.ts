// The caller owns ticket access, attachment identity and stale-response checks.
export function downloadSupportBlob(file: Blob, filename: string): void {
  const url = URL.createObjectURL(file);
  const anchor = document.createElement('a');
  anchor.href = url;
  anchor.download = filename || 'support-attachment';
  anchor.click();
  URL.revokeObjectURL(url);
}

export function downloadAttachmentFile(attachment: { filename: string; content_type: string; content_base64?: string }): void {
  if (!attachment.content_base64) return;
  const binary = atob(attachment.content_base64);
  const bytes = new Uint8Array(binary.length);
  for (let index = 0; index < binary.length; index += 1) {
    bytes[index] = binary.charCodeAt(index);
  }
  downloadSupportBlob(
    new Blob([bytes], { type: attachment.content_type || 'application/octet-stream' }),
    attachment.filename,
  );
}
