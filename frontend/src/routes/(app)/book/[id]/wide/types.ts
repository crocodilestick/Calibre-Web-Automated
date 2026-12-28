import type { BookDetail, BookListItem, NewsOfSeries } from '$api';

export interface WideProps {
	book: BookDetail;
	series: BookListItem[];
	news: NewsOfSeries | null;
	readable: BookDetail['formats'];
	canRead: boolean;
	canDownload: boolean;
}
