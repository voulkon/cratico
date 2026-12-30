import React from 'react';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { MemoryRouter, Routes, Route, useLocation, useNavigate } from 'react-router-dom';
import ScrollManager from '../ScrollManager';

let scrollY = 0;

beforeEach(() => {
  sessionStorage.clear();
  scrollY = 0;
  Object.defineProperty(window, 'scrollY', {
    configurable: true,
    get: () => scrollY,
  });
  Object.defineProperty(window, 'pageYOffset', {
    configurable: true,
    get: () => scrollY,
  });
  window.scrollTo = jest.fn((x, y) => {
    scrollY = y;
    window.dispatchEvent(new Event('scroll'));
  });
});

const Page = ({ label, to }) => {
  const navigate = useNavigate();
  return (
    <div>
      <h1>{label}</h1>
      <button onClick={() => navigate(to)}>go</button>
      <button onClick={() => navigate(-1)}>back</button>
    </div>
  );
};

const setWindowScroll = (y) => {
  scrollY = y;
  window.dispatchEvent(new Event('scroll'));
};

test('restores window scroll position on Back navigation', async () => {
  render(
    <MemoryRouter initialEntries={['/a']}>
      <ScrollManager />
      <Routes>
        <Route path="/a" element={<Page label="A" to="/b" />} />
        <Route path="/b" element={<Page label="B" to="/a" />} />
      </Routes>
    </MemoryRouter>
  );

  // Scroll down on page A, then navigate to B.
  setWindowScroll(400);
  fireEvent.click(screen.getAllByText('go')[0]);

  await waitFor(() => expect(screen.getByText('B')).toBeInTheDocument());
  expect(scrollY).toBe(0);

  // Scroll on B, then press Back.
  setWindowScroll(120);
  fireEvent.click(screen.getAllByText('back')[0]);

  await waitFor(() => expect(screen.getByText('A')).toBeInTheDocument());
  await waitFor(() => expect(scrollY).toBe(400));
});

test('navigating to a new entry scrolls to the top', async () => {
  render(
    <MemoryRouter initialEntries={['/a']}>
      <ScrollManager />
      <Routes>
        <Route path="/a" element={<Page label="A" to="/b" />} />
        <Route path="/b" element={<Page label="B" to="/a" />} />
      </Routes>
    </MemoryRouter>
  );

  setWindowScroll(250);
  fireEvent.click(screen.getAllByText('go')[0]);

  await waitFor(() => expect(screen.getByText('B')).toBeInTheDocument());
  await waitFor(() => expect(scrollY).toBe(0));
});

const FilterPage = () => {
  const navigate = useNavigate();
  const location = useLocation();
  return (
    <div>
      <h1>Filters {location.search}</h1>
      <button onClick={() => navigate('/filters?type=1', { replace: true })}>
        apply
      </button>
    </div>
  );
};

test('same-page replace navigation keeps the scroll position', async () => {
  render(
    <MemoryRouter initialEntries={['/filters']}>
      <ScrollManager />
      <Routes>
        <Route path="/filters" element={<FilterPage />} />
      </Routes>
    </MemoryRouter>
  );

  setWindowScroll(320);
  fireEvent.click(screen.getByText('apply'));

  await waitFor(() => expect(screen.getByText('Filters ?type=1')).toBeInTheDocument());
  expect(scrollY).toBe(320);
});
