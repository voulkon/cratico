import React from 'react';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { TranslationProvider } from '../../contexts/TranslationContext';
import OrgChartViewer from '../org-chart';
import organizationApi from '../../api/organizationApi';

jest.mock('../../api/organizationApi', () => ({
  __esModule: true,
  default: {
    getOrgChart: jest.fn(),
    getOrgChartChildren: jest.fn(),
  },
}));

const renderChart = (orgUid = 'ORG-1') =>
  render(
    <MemoryRouter>
      <TranslationProvider>
        <OrgChartViewer orgUid={orgUid} />
      </TranslationProvider>
    </MemoryRouter>
  );

describe('OrgChartViewer', () => {
  beforeEach(() => {
    jest.clearAllMocks();
    localStorage.setItem('preferred-language', 'en');
  });

  it('loads only the first level and fetches unit children on click', async () => {
    organizationApi.getOrgChart.mockResolvedValue({
      node: {
        id: 'ORG-1',
        type: 'organization',
        name: 'Test Organization',
        title: 'Organization',
        has_children: true,
      },
      children: [
        {
          id: 'UNIT-1',
          type: 'unit',
          name: 'Top Unit',
          title: 'Unit',
          has_children: true,
        },
      ],
    });
    organizationApi.getOrgChartChildren.mockResolvedValue({
      node: {
        id: 'UNIT-1',
        type: 'unit',
        name: 'Top Unit',
        title: 'Unit',
        has_children: true,
      },
      children: [
        {
          id: 'SIGNER-1',
          type: 'signer',
          name: 'Maria Alpha',
          title: 'Director',
          has_children: false,
        },
      ],
    });

    renderChart();

    expect(await screen.findByText('Test Organization')).toBeInTheDocument();
    expect(screen.getByText('Top Unit')).toBeInTheDocument();
    expect(organizationApi.getOrgChart).toHaveBeenCalledWith('ORG-1');
    expect(organizationApi.getOrgChartChildren).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole('button', { name: /Top Unit/ }));

    await waitFor(() =>
      expect(organizationApi.getOrgChartChildren).toHaveBeenCalledWith(
        'ORG-1',
        'unit',
        'UNIT-1'
      )
    );
    expect(await screen.findByText('Maria Alpha')).toBeInTheDocument();
  });

  it('expands all loaded levels and collapses everything', async () => {
    organizationApi.getOrgChart.mockResolvedValue({
      node: {
        id: 'ORG-1',
        type: 'organization',
        name: 'Test Organization',
        title: 'Organization',
        has_children: true,
      },
      children: [
        {
          id: 'UNIT-1',
          type: 'unit',
          name: 'Top Unit',
          title: 'Unit',
          has_children: true,
        },
      ],
    });
    organizationApi.getOrgChartChildren.mockImplementation((orgUid, type, id) => {
      if (id === 'UNIT-1') {
        return Promise.resolve({
          node: {
            id: 'UNIT-1',
            type: 'unit',
            name: 'Top Unit',
            title: 'Unit',
            has_children: true,
          },
          children: [
            {
              id: 'UNIT-1-1',
              type: 'unit',
              name: 'Sub Unit',
              title: 'Unit',
              has_children: true,
            },
          ],
        });
      }
      if (id === 'UNIT-1-1') {
        return Promise.resolve({
          node: {
            id: 'UNIT-1-1',
            type: 'unit',
            name: 'Sub Unit',
            title: 'Unit',
            has_children: true,
          },
          children: [
            {
              id: 'SIGNER-DEEP',
              type: 'signer',
              name: 'Deep Signer',
              title: 'Director',
              has_children: false,
            },
          ],
        });
      }
      return Promise.resolve({ children: [] });
    });

    renderChart();

    expect(await screen.findByText('Test Organization')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /Expand all/i }));

    expect(await screen.findByText('Deep Signer')).toBeInTheDocument();
    expect(organizationApi.getOrgChartChildren).toHaveBeenCalledWith(
      'ORG-1',
      'unit',
      'UNIT-1'
    );
    expect(organizationApi.getOrgChartChildren).toHaveBeenCalledWith(
      'ORG-1',
      'unit',
      'UNIT-1-1'
    );

    fireEvent.click(screen.getByRole('button', { name: /Collapse all/i }));

    expect(screen.queryByText('Deep Signer')).not.toBeInTheDocument();
    expect(screen.queryByText('Sub Unit')).not.toBeInTheDocument();
  });

  it('shows an error state and retries the root request', async () => {
    organizationApi.getOrgChart
      .mockRejectedValueOnce(new Error('network down'))
      .mockResolvedValueOnce({
        node: {
          id: 'ORG-1',
          type: 'organization',
          name: 'Test Organization',
          title: 'Organization',
          has_children: false,
        },
        children: [],
      });

    renderChart();

    expect(await screen.findByText('Error loading chart')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /Retry/i }));

    expect(await screen.findByText('Test Organization')).toBeInTheDocument();
    expect(organizationApi.getOrgChart).toHaveBeenCalledTimes(2);
  });
});
