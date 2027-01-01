// This is a minimalist subset type of `@types/swagger-ui-dist` specific to the SEED usage that fixes `requestInterceptor`
declare module 'swagger-ui-dist/swagger-ui-es-bundle' {
  type Request = Record<string, unknown>

  interface SwaggerUIOptions {
    [key: string]: unknown;
    dom_id: string;
    spec: Record<string, unknown>;
    requestInterceptor: (request: Request) => Request | Promise<Request>;
  }

  // The parts of the running UI that the page uses
  interface SwaggerUISystem {
    layoutActions: {
      clearScrollToVirtualizedOperation: () => void;
      scrollToVirtualizedOperation: (path: string[]) => void;
      show: (path: string[], shown: boolean) => void;
      updateFilter: (text: string | false) => void;
    };
    specSelectors: {
      taggedOperations: () => { keySeq: () => { toArray: () => string[] } };
    };
  }

  export default function SwaggerUI(options: SwaggerUIOptions): SwaggerUISystem
}
