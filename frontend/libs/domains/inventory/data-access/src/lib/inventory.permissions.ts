/** Permission codes of the inventory module (backend: modules/inv/common.py). */
export const INV_ITEM_VIEW = 'inv.item.view';
export const INV_ITEM_MANAGE = 'inv.item.manage';
export const INV_LOCATION_MANAGE = 'inv.location.manage';
export const INV_STOCK_VIEW = 'inv.stock.view';
export const INV_GRN_MANAGE = 'inv.grn.manage';
export const INV_TRANSFER_MANAGE = 'inv.transfer.manage';
export const INV_STOCK_ADJUST = 'inv.stock.adjust';
/** Approve or reject waiting adjustments; the holder's own adjustments post at once. */
export const INV_ADJUSTMENT_APPROVE = 'inv.adjustment.approve';
/** Item list import (backend: modules/inv/item_list_import.py). */
export const INV_ITEM_IMPORT = 'inv.item.import';
export const INV_ITEM_IMPORT_VIEW = 'inv.item.import.view';
export const INV_ITEM_IMPORT_OVERWRITE = 'inv.item.import.overwrite';
/** Bulk price import (backend: modules/inv/prices.py). */
export const INV_PRICE_IMPORT = 'inv.price.import';
export const INV_PRICE_IMPORT_VIEW = 'inv.price.import.view';
export const INV_PRICE_APPROVE = 'inv.price.approve';
/** Barcodes and labels (backend: modules/inv/barcode_service.py). */
export const INV_BARCODE_MANAGE = 'inv.barcode.manage';
export const INV_BARCODE_LINK = 'inv.barcode.link';
/** Put-away and bin moves (backend: modules/inv/binmove_service.py). */
export const INV_BINMOVE_MANAGE = 'inv.binmove.manage';
export const INV_COUNT_MANAGE = 'inv.count.manage';
export const INV_COUNT_APPROVE = 'inv.count.approve';

export const INV_ITEM_VIEW_PERMISSIONS = [
  INV_ITEM_VIEW,
  INV_ITEM_MANAGE,
] as const;
/** Screens that show stock: anyone who looks at it or moves it. */
export const INV_STOCK_USER_PERMISSIONS = [
  INV_STOCK_VIEW,
  INV_GRN_MANAGE,
  INV_TRANSFER_MANAGE,
  INV_STOCK_ADJUST,
] as const;
export const INV_ANY_PERMISSIONS = [
  ...INV_ITEM_VIEW_PERMISSIONS,
  INV_LOCATION_MANAGE,
  ...INV_STOCK_USER_PERMISSIONS,
] as const;
export const INV_GRN_VIEW_PERMISSIONS = [
  INV_GRN_MANAGE,
  INV_STOCK_VIEW,
] as const;
export const INV_TRANSFER_VIEW_PERMISSIONS = [
  INV_TRANSFER_MANAGE,
  INV_STOCK_VIEW,
] as const;
export const INV_ADJUSTMENT_VIEW_PERMISSIONS = [
  INV_STOCK_ADJUST,
  INV_STOCK_VIEW,
  INV_ADJUSTMENT_APPROVE,
] as const;
/** The item import screen: importers, and those who only read the history. */
export const INV_ITEM_IMPORT_PERMISSIONS = [
  INV_ITEM_IMPORT,
  INV_ITEM_IMPORT_VIEW,
] as const;
/** The price import screen: importers, history readers and approvers. */
export const INV_PRICE_IMPORT_PERMISSIONS = [
  INV_PRICE_IMPORT,
  INV_PRICE_IMPORT_VIEW,
  INV_PRICE_APPROVE,
] as const;
/** Reservations, stock issues, defective returns (backend: modules/inv/common.py). */
export const INV_RESERVATION_MANAGE = 'inv.reservation.manage';
export const INV_STOCK_ISSUE = 'inv.stock.issue';
export const INV_DEFECTIVE_MANAGE = 'inv.defective.manage';
export const PUR_PO_MANAGE = 'pur.po.manage';
/** Screens that read reservations, issues and defective returns. */
export const INV_ISSUE_VIEW_PERMISSIONS = [
  INV_STOCK_ISSUE,
  INV_RESERVATION_MANAGE,
  INV_DEFECTIVE_MANAGE,
  ...INV_STOCK_USER_PERMISSIONS,
] as const;
/** Reorder and movement analysis: stock users, item managers and buyers. */
export const INV_PLANNING_PERMISSIONS = [
  ...INV_STOCK_USER_PERMISSIONS,
  INV_ITEM_MANAGE,
  PUR_PO_MANAGE,
] as const;
