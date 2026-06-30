<template>
  <div class="result-table">
    <el-table
      :data="data"
      border
      stripe
      size="small"
      :max-height="maxHeight"
      style="width: 100%"
      :v-loading="loading && data.length === 0"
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
    <div v-if="pageInfo" class="result-table__pagination">
      <span class="result-table__total">
        共 {{ pageInfo.total }} 条，第 {{ pageInfo.page }}/{{ pageInfo.total_pages }} 页
      </span>
      <el-pagination
        small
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
  maxHeight: 400,
})

defineEmits<{
  (e: 'page-change', page: number): void
}>()
</script>

<style scoped>
.result-table {
  margin-top: 4px;
}

.result-table__pagination {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 12px 0 4px;
}

.result-table__total {
  font-size: 13px;
  color: #909399;
}
</style>
