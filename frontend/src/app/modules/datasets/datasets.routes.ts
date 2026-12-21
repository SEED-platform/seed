import type { Routes } from '@angular/router'
import { DataMappingComponent } from './data-mappings'
import { DatasetComponent } from './dataset/dataset.component'
import { DatasetsComponent } from './datasets.component'
import { PairingComponent } from './pairing'

export default [
  {
    path: '',
    title: 'Data',
    component: DatasetsComponent,
  },
  {
    path: ':id',
    title: 'Dataset Detail',
    component: DatasetComponent,
  },
  {
    path: 'mappings/:id',
    title: 'Data Mappings',
    component: DataMappingComponent,
  },
  {
    path: 'pairing/:id/:type',
    title: 'Pairing',
    component: PairingComponent,
  },
] satisfies Routes
