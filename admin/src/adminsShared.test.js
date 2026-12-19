import { describe, it, expect } from 'vitest';
import { adminCountText, createFormProblem, roleLabel } from './adminsShared';

describe('adminCountText', () => {
  it('counts people', () => {
    expect(adminCountText(4)).toBe('4 people can sign in to this panel');
    expect(adminCountText(1)).toBe('1 person can sign in to this panel');
    expect(adminCountText(0)).toBe('');
    expect(adminCountText(undefined)).toBe('');
  });
});

describe('createFormProblem', () => {
  const ok = { name: 'A', email: 'a@b.co', password: '12345678', role: 'admin' };
  it('accepts a full form', () => expect(createFormProblem(ok)).toBeNull());
  it('asks for every field', () => {
    expect(createFormProblem({ ...ok, name: ' ' })).toBe('Please fill in all fields');
    expect(createFormProblem({ ...ok, email: '' })).toBe('Please fill in all fields');
    expect(createFormProblem({ ...ok, password: '' })).toBe('Please fill in all fields');
  });
  it('wants 8 characters', () => expect(createFormProblem({ ...ok, password: '1234567' })).toBe('Password must be at least 8 characters'));
});

describe('roleLabel', () => {
  it('names roles', () => {
    expect(roleLabel('super_admin')).toBe('Super admin');
    expect(roleLabel('weird')).toBe('weird');
    expect(roleLabel(null)).toBe('');
  });
});
