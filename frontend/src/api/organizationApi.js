import apiClient from './client';

const organizationApi = {
  getOrgChart: async (orgUid) => {
    const response = await apiClient.get('/org-chart-api/', {
      params: { org_uid: orgUid },
    });
    return response.data;
  },

  getOrgChartChildren: async (orgUid, parentType, parentId) => {
    const response = await apiClient.get('/org-chart-api/', {
      params: {
        org_uid: orgUid,
        parent_type: parentType,
        parent_id: parentId,
      },
    });
    return response.data;
  },
};

export default organizationApi;
