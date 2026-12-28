import { Injectable, inject } from '@angular/core';
import { Observable } from 'rxjs';
import {
  ApiClient,
  BranchPremises,
  BranchPremisesUpdate,
  RegionBranch,
  RegionOut,
  WarehouseBranch,
  WarehouseBranchCreate,
  WarehouseCreate,
  WarehouseMap,
  WarehouseOut,
  WarehouseUpdate,
  createBranch,
  createWarehouse,
  getWarehouseMap,
  listRegionBranches,
  listRegions,
  updateBranchPremises,
  updateBranchWarehouse,
  updateWarehouse,
  withRowVersion,
} from '@trishul/core-api';

/**
 * /core/warehouses: the warehouses and which branch each one supplies. A warehouse is a location of
 * type Warehouse; a branch points at the warehouse that supplies it.
 */
@Injectable({ providedIn: 'root' })
export class WarehouseApi {
  private readonly api = inject(ApiClient);

  load(): Observable<WarehouseMap> {
    return this.api.call(getWarehouseMap);
  }

  create(body: WarehouseCreate): Observable<WarehouseOut> {
    return this.api.call(createWarehouse, { body });
  }

  /** A new branch or service point, optionally under a warehouse straight away. */
  createBranch(body: WarehouseBranchCreate): Observable<WarehouseBranch> {
    return this.api.call(createBranch, { body });
  }

  /** rowVersion comes with the warehouse; a newer change by someone else gives 409. */
  update(
    warehouse: WarehouseOut,
    body: WarehouseUpdate,
  ): Observable<WarehouseOut> {
    return this.api.call(
      updateWarehouse,
      { warehouseId: warehouse.id, body },
      withRowVersion(warehouse.rowVersion),
    );
  }

  /** Sets the warehouse that supplies a branch, or null for none. */
  assign(
    branch: WarehouseBranch,
    warehouseId: number | null,
  ): Observable<WarehouseBranch> {
    return this.api.call(
      updateBranchWarehouse,
      { branchId: branch.id, body: { warehouseId } },
      withRowVersion(branch.rowVersion),
    );
  }

  /** Owned, rented, leased or shared premises of a warehouse or branch, and its lease. */
  updatePremises(
    site: WarehouseBranch | WarehouseOut,
    body: BranchPremisesUpdate,
  ): Observable<BranchPremises> {
    return this.api.call(
      updateBranchPremises,
      { branchId: site.id, body },
      withRowVersion(site.rowVersion),
    );
  }

  /** The regions (Coastal, West) for the dropdown, with their warehouse and branch counts. */
  regions(): Observable<RegionOut[]> {
    return this.api.call(listRegions);
  }

  /** The warehouses, branches and service points of one region. */
  regionBranches(regionId: number): Observable<RegionBranch[]> {
    return this.api.call(listRegionBranches, { regionId });
  }
}
