import { z } from 'zod';

export const adminCliTokenSchema = z.object({
  token_id: z.string(),
  label: z.string(),
  scope: z.literal('read_only'),
  resource_read: z.boolean().default(false),
  status: z.enum(['active', 'revoked', 'expired']),
  created_by: z.string(),
  created_at: z.string().nullable(),
  expires_at: z.string().nullable(),
  revoked_at: z.string().nullable(),
  revoked_by: z.string().nullable(),
  last_used_at: z.string().nullable(),
  last_used_ip: z.string().nullable(),
});

export type AdminCliToken = z.infer<typeof adminCliTokenSchema>;

export const adminCliTokenListSchema = z.object({
  tokens: z.array(adminCliTokenSchema),
});

export const issuedAdminCliTokenSchema = z.object({
  token: z.string(),
  token_id: z.string(),
  label: z.string(),
  scope: z.literal('read_only'),
  resource_read: z.boolean().default(false),
  status: z.literal('active'),
  created_at: z.string(),
  expires_at: z.string(),
});

export type IssuedAdminCliToken = z.infer<typeof issuedAdminCliTokenSchema>;

export function readAdminCliTokens(data: unknown): AdminCliToken[] {
  return adminCliTokenListSchema.parse(data).tokens;
}

export function readIssuedAdminCliToken(data: unknown): IssuedAdminCliToken {
  return issuedAdminCliTokenSchema.parse(data);
}
