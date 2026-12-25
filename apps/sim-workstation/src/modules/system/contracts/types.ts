

export type UserRole = 'admin' | 'operator' | 'viewer'

export interface AppUser {
  id: string; name: string; role: UserRole; createdAt: string; updatedAt: string;
}

export interface UserCreateInput { name?: string; role: UserRole }

export interface UserUpdateInput { name?: string; role?: UserRole }

export interface AuditLogEntry {
  id: string; actorId: string; actorName: string; action: string;
  entityType: string; entityId: string; detail: string; createdAt: string;
}
