// Models and API functions generated from the backend's OpenAPI document (nx run core-api:generate).
export * from './generated';
// Inventory screens still import TransferDetail; generation renamed it after the HR transfer schema used the same title.
export type { TrishulApiModulesInvDocSchemasTransferDetail as TransferDetail } from './generated';
export * from './lib/api-client';
export * from './lib/http-context';
