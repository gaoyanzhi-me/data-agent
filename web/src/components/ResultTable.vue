<template>
  <div class="result-table">
    <div class="table-wrapper">
      <el-table
        :data="data"
        stripe
        size="small"
        :max-height="maxHeight"
        style="width: 100%"
      >
        <el-table-column
          v-for="col in columns"
          :key="col"
          :prop="col"
          :label="col"
          :min-width="120"
          show-overflow-tooltip
        />
      </el-table>
    </div>
    <div v-if="pageInfo" class="result-table__pagination">
      <span class="result-table__total">
        共 {{ pageInfo.total }} 条
      </span>
      <el-pagination
        size="small"
        background
        layout="prev, pager, next"
        :total="pageInfo.total"
        :page-size="pageInfo.page_size"
        :current-page="pageInfo.page"
        @current-change="(p: number) => $emit('page-change', p)"
      />
    </div>
  </div>
</template>

<script setup lang="ts">
interface PageInfo {
  total: number
  page: number
  page_size: number
  total_pages: number
}

interface Props {
  data: any[]
  columns: string[]
  pageInfo: PageInfo
  loading?: boolean
  maxHeight?: number
}

withDefaults(defineProps<Props>(), {
  loading: false,
  maxHeight: 360,
})

defineEmits<{
  (e: 'page-change', page: number): void
}>()
</script>

<style scoped>
.result-table {
  margin-top: 4px;
}

.table-wrapper {
  border: 1px solid #e5e7eb;
  border-radius: 12px;
  overflow: hidden;
}

:deep(.el-table) {
  --el-table-header-bg-color: #f9fafb;
  --el-table-header-text-color: #374151;
  --el-table-row-hover-bg-color: #f3f4f6;
  --el-table-border-color: #e5e7eb;
}

:deep(.el-table th.el-table__cell) {
  font-weight: 600;
  font-size: 13px;
  padding: 10px 0;
}

:deep(.el-table .cell) {
  padding: 0 12px;
}

.result-table__pagination {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 10px 4px;
}

.result-table__total {
  font-size: 13px;
  color: #6b7280;
}

:deep(.el-pagination.is-background .el-pager li.is-active) {
  background: #4f46e5 !important;
}

@media (max-width: 640px) {
  .result-table__pagination {
    flex-direction: column;
    gap: 10px;
    align-items: flex-start;
  }
}
</style>
