/** Test-only E2E accounts (created by bootstrap.spec.ts). Never personal credentials. */

export type Role = 'admin' | 'operator' | 'viewer';

export interface Account {
  username: string;
  password: string;
}

export const ACCOUNTS: Record<Role, Account> = {
  admin: { username: 'e2e-admin', password: 'E2e-admin-pass-123' },
  operator: { username: 'e2e-operator', password: 'E2e-operator-pass-123' },
  viewer: { username: 'e2e-viewer', password: 'E2e-viewer-pass-123' },
};

export const NEW_ACCOUNT: Account = {
  username: 'e2e-new-user',
  password: 'E2e-new-user-pass-123',
};
