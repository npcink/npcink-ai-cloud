import manifest from '@/features/admin/cli-tokens/macos-installer.json';
import installer from './installer.generated.json';

export async function GET(_request: Request, { params }: { params: Promise<{ file: string }> }) {
  const { file } = await params;
  if (`/downloads/npcink/${file}` !== manifest.path) return new Response(null, { status: 404 });
  return new Response(installer.body, {
    headers: {
      'Content-Type': 'text/plain; charset=utf-8',
      'Content-Disposition': `attachment; filename="${file}"`,
      'Cache-Control': 'no-cache',
      'X-Content-Type-Options': 'nosniff',
    },
  });
}
